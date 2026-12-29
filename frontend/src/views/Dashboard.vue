<template>
  <div class="dash">
    <!-- ==================== VISUAL ANALYTICS DECK (3 ECHARTS) ==================== -->
    <section class="charts-hero">
      <!-- Chart 1: Cluster GPU Allocation Donut + Quick Idle Picker -->
      <article class="panel chart-card donut-card">
        <div class="cc-head">
          <span class="cc-title">显卡空闲分布</span>
          <span class="pill pill-idle num">{{ clusterStats.onlineHosts }}/{{ clusterStats.totalHosts }} 在线</span>
        </div>
        <EChartBox
          :option="donutOption"
          :height="176"
          :empty="clusterStats.totalGpus === 0"
          empty-text="等待采集显卡数据"
        />
        <div v-if="bestIdleNode" class="quick-pick">
          <button class="qp-copy mono" @click="copyHostIdle(bestIdleNode.host, bestIdleNode.idleGpus)">
            <Icon name="copy" :size="12" />
            <span>{{ bestIdleNode.host.name }} 空闲 {{ bestIdleNode.idleGpus.map((g) => g.index).join(',') }}</span>
          </button>
          <el-button
            size="small"
            type="primary"
            round
            @click="$router.push(`/host/${bestIdleNode.host.id}/terminal`)"
          >
            直连
          </el-button>
        </div>
      </article>

      <!-- Chart 2: Per-Node VRAM vs GPU Utilization Grouped Bar -->
      <article class="panel chart-card">
        <div class="cc-head">
          <span class="cc-title">各节点算力 &amp; 显存对比</span>
          <span class="muted small">点击柱条进节点</span>
        </div>
        <EChartBox
          :option="nodeCompareOption"
          :height="212"
          :empty="!store.hosts.length"
          @chart-click="onNodeBarClick"
        />
      </article>

      <!-- Chart 3: Live Multi-Node Cluster Trend Area Chart -->
      <article class="panel chart-card trend-card">
        <div class="cc-head">
          <span class="cc-title">全集群实时趋势</span>
          <div class="cc-controls">
            <el-select v-model="trendMetric" size="small" style="width: 108px" @change="loadTrend">
              <el-option label="GPU 算力" value="gpu_util" />
              <el-option label="显存占比" value="gpu_mem_pct" />
              <el-option label="峰值温度" value="gpu_temp" />
              <el-option label="GPU 功耗" value="gpu_power" />
              <el-option label="CPU 负载" value="cpu" />
            </el-select>
            <el-radio-group v-model="trendRange" size="small" @change="loadTrend">
              <el-radio-button value="1h">1h</el-radio-button>
              <el-radio-button value="6h">6h</el-radio-button>
              <el-radio-button value="24h">24h</el-radio-button>
            </el-radio-group>
          </div>
        </div>
        <LineChart
          :series="trendData.series"
          :unit="trendData.unit"
          :height="212"
        />
      </article>
    </section>

    <!-- Compact Visual KPI Pills -->
    <section class="kpi-row">
      <div class="kpi-pill">
        <span class="kpi-ico sky"><Icon name="gpu" :size="17" /></span>
        <div class="kpi-body">
          <span class="kpi-k">总显存</span>
          <b class="kpi-v display-num">{{ fmtGiB(clusterStats.vramUsed) }} <small>/ {{ fmtGiB(clusterStats.vramTotal) }}</small></b>
        </div>
        <span class="pill pill-primary num">{{ clusterStats.vramPct.toFixed(0) }}%</span>
      </div>

      <div class="kpi-pill">
        <span class="kpi-ico mint"><Icon name="zap" :size="17" /></span>
        <div class="kpi-body">
          <span class="kpi-k">集群总功耗</span>
          <b class="kpi-v display-num">{{ clusterStats.powerDraw }} <small>W</small></b>
        </div>
        <span class="pill pill-muted num">均算力 {{ clusterStats.avgUtil.toFixed(0) }}%</span>
      </div>

      <div class="kpi-pill">
        <span class="kpi-ico rose"><Icon name="thermometer" :size="17" /></span>
        <div class="kpi-body">
          <span class="kpi-k">最高卡温</span>
          <b class="kpi-v display-num" :style="{ color: tempColor(clusterStats.maxTemp) }">
            {{ clusterStats.maxTemp !== null ? clusterStats.maxTemp + '°C' : '-' }}
          </b>
        </div>
        <span class="pill" :class="(clusterStats.maxTemp || 0) >= 82 ? 'pill-hot' : 'pill-idle'">
          {{ (clusterStats.maxTemp || 0) >= 82 ? '注意散热' : '温控良好' }}
        </span>
      </div>

      <button class="kpi-pill clickable" @click="$router.push('/processes')">
        <span class="kpi-ico violet"><Icon name="activity" :size="17" /></span>
        <div class="kpi-body">
          <span class="kpi-k">活跃 GPU 任务</span>
          <b class="kpi-v display-num">{{ clusterStats.totalProcs }} <small>进程</small></b>
        </div>
        <span v-if="clusterStats.myProcs" class="pill pill-primary num">我的 {{ clusterStats.myProcs }}</span>
        <span v-else class="pill pill-muted">排行 →</span>
      </button>
    </section>

    <!-- Missing Credentials Reminder -->
    <div v-if="unconfiguredCount > 0" class="cred-strip">
      <Icon name="key" :size="15" />
      <span>还有 <b>{{ unconfiguredCount }}</b> 台节点未配置个人 SSH 凭据</span>
      <el-button size="small" type="primary" plain round @click="$router.push('/credentials')">
        批量配置
      </el-button>
    </div>

    <el-alert
      v-if="store.hostsError"
      type="error"
      :title="store.hostsError"
      show-icon
      :closable="false"
    />

    <!-- View Mode & Quick Filter Bar -->
    <div class="filter-bar">
      <div class="segmented">
        <button :class="{ active: viewMode === 'nodes' }" @click="viewMode = 'nodes'">
          <Icon name="server" :size="14" /> 节点视图
        </button>
        <button :class="{ active: viewMode === 'matrix' }" @click="viewMode = 'matrix'">
          <Icon name="grid" :size="14" /> GPU 矩阵
          <span class="seg-num num">{{ filteredGpus.length }}</span>
        </button>
        <button :class="{ active: viewMode === 'thermal' }" @click="viewMode = 'thermal'">
          <Icon name="thermometer" :size="14" /> 温功分布图
        </button>
      </div>

      <div class="quick-pills">
        <button
          v-for="f in QUICK_FILTERS"
          :key="f.key"
          class="q-pill"
          :class="{ active: quickFilter === f.key }"
          @click="quickFilter = f.key"
        >
          {{ f.label }}
        </button>
      </div>

      <div class="spacer" />

      <el-select
        v-if="viewMode === 'matrix'"
        v-model="gpuSort"
        size="small"
        style="width: 142px"
      >
        <el-option label="剩余显存优先" value="free_desc" />
        <el-option label="利用率最低" value="util_asc" />
        <el-option label="温度最低" value="temp_asc" />
        <el-option label="节点顺序" value="node" />
      </el-select>

      <el-input
        v-model="keyword"
        size="small"
        clearable
        placeholder="搜节点 / 卡型 / 成员…"
        style="width: 210px"
      >
        <template #prefix><Icon name="search" :size="14" /></template>
      </el-input>
    </div>

    <!-- ==================== VIEW 1: NODE CARDS ==================== -->
    <div v-if="viewMode === 'nodes'" class="nodes-grid">
      <article v-for="h in filteredHosts" :key="h.id" class="panel node-card">
        <header class="nc-head">
          <div class="nc-ident" @click="$router.push(`/host/${h.id}`)">
            <span class="beacon" :class="[h.status, h.status === 'online' ? 'pulse' : '']" />
            <div class="nc-titles">
              <div class="nc-row1">
                <span class="nc-name">{{ h.name }}</span>
                <span class="nc-ip mono">{{ h.ip }}</span>
                <span class="pill" :class="statusPillClass(h.status)">
                  {{ STATUS_TEXT[h.status] || h.status }}
                </span>
                <span v-if="h.in_maintenance" class="pill pill-load">维护中</span>
                <span v-if="h.expected_gpu_count && (h.snapshot?.gpus || []).length < h.expected_gpu_count" class="pill pill-hot num">
                  掉卡 {{ (h.snapshot?.gpus || []).length }}/{{ h.expected_gpu_count }}
                </span>
                <span v-if="idleOf(h).length" class="pill pill-idle num">
                  {{ idleOf(h).length }}/{{ (h.snapshot?.gpus || []).length }} 空闲
                </span>
              </div>
              <div v-if="h.note" class="nc-note" :title="h.note">{{ h.note }}</div>
            </div>
          </div>

          <div class="nc-actions">
            <button
              v-if="idleOf(h).length"
              class="act-btn ghost"
              :title="`复制本机空闲卡号`"
              @click="copyHostIdle(h, idleOf(h))"
            >
              <Icon name="copy" :size="13" />
              <span>空闲卡</span>
            </button>
            <button class="act-btn primary" @click="$router.push(`/host/${h.id}/terminal`)">
              <Icon name="terminal" :size="14" />
              <span>终端</span>
            </button>
            <button class="act-btn" @click="$router.push(`/host/${h.id}/files`)">
              <Icon name="folder" :size="14" />
              <span>文件</span>
            </button>
            <button class="act-btn" @click="$router.push(`/host/${h.id}`)">
              <Icon name="activity" :size="14" />
              <span>曲线</span>
            </button>
          </div>
        </header>

        <div class="nc-body">
          <HostSummary v-if="h.snapshot" :host="h" :compact="true" />
          <div v-else class="nc-empty">
            <el-alert
              v-if="h.probe_ok === false"
              type="error"
              :title="'探活失败：' + (h.probe_error || '无法连接')"
              :closable="false"
              show-icon
            />
            <el-alert
              v-else-if="h.last_error"
              type="error"
              :title="h.last_error"
              :closable="false"
              show-icon
            />
            <div v-else class="muted">等待首次采集…</div>
          </div>
        </div>

        <footer class="nc-foot">
          <div class="nf-left">
            <template v-if="h.has_credential">
              <Icon name="key" :size="13" />
              <span class="mono"><b>{{ h.ssh_user }}</b></span>
            </template>
            <button v-else class="link-btn" @click="$router.push('/credentials')">
              <Icon name="key" :size="13" />
              <span>未配凭据</span>
            </button>
          </div>
          <div class="nf-right num">
            <span v-if="h.snapshot?.clock_skew" class="pill pill-load">
              时钟偏差 {{ Math.round(h.snapshot.clock_skew) }}s
            </span>
            <span>采集 {{ fmtRel(h.last_seen_at) }}</span>
          </div>
        </footer>
      </article>

      <div v-if="!filteredHosts.length" class="panel empty-state">
        <Icon name="search" :size="24" />
        <div class="es-title">没有符合筛选条件的节点</div>
        <el-button size="small" @click="resetFilters">重置筛选</el-button>
      </div>
    </div>

    <!-- ==================== VIEW 2: CLUSTER GPU MATRIX ==================== -->
    <div v-else-if="viewMode === 'matrix'" class="panel matrix-panel">
      <div v-if="filteredGpus.length" class="matrix-grid">
        <div v-for="item in filteredGpus" :key="`${item.host.id}-${item.gpu.index}`" class="matrix-cell">
          <div class="mc-top">
            <button class="mc-host" @click="$router.push(`/host/${item.host.id}`)">
              <span class="beacon" :class="item.host.status" />
              <b>{{ item.host.name }}</b>
              <span class="mono muted">{{ item.host.ip }}</span>
            </button>
            <button
              class="mc-term"
              title="打开终端"
              @click="$router.push(`/host/${item.host.id}/terminal`)"
            >
              <Icon name="terminal" :size="12" />
            </button>
          </div>
          <GpuBlade
            :gpu="item.gpu"
            :procs="item.host.snapshot?.gpu_procs || []"
            :host-name="item.host.name"
            :compact="false"
          />
        </div>
      </div>
      <div v-else class="empty-state">
        <Icon name="gpu" :size="24" />
        <div class="es-title">没有匹配条件的显卡</div>
        <el-button size="small" @click="resetFilters">查看全部</el-button>
      </div>
    </div>

    <!-- ==================== VIEW 3: THERMAL & POWER VISUAL OVERVIEW ==================== -->
    <div v-else class="panel thermal-panel">
      <div class="panel-head">
        <span class="panel-title">
          <Icon name="thermometer" :size="16" />
          <span>全集群显卡温度 × 显存 × 功耗全景图</span>
        </span>
        <span class="muted small">点击任意显卡条目查看对应节点详情</span>
      </div>
      <div class="panel-body">
        <EChartBox
          :option="thermalBarOption"
          :height="Math.max(320, filteredGpus.length * 26 + 60)"
          :empty="!filteredGpus.length"
          @chart-click="onThermalClick"
        />
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { get } from '../api'
import {
  copyText,
  fmtGiB,
  fmtRel,
  gpuFreeBytes,
  isGpuIdle,
  memPct,
  shortGpuName,
  STATUS_TEXT,
  tempColor,
} from '../format'
import { clusterStats, store } from '../store'
import EChartBox from '../components/EChartBox.vue'
import GpuBlade from '../components/GpuBlade.vue'
import HostSummary from '../components/HostSummary.vue'
import Icon from '../components/Icon.vue'
import LineChart from '../components/LineChart.vue'

const router = useRouter()
const viewMode = ref('nodes')
const quickFilter = ref('all')
const gpuSort = ref('free_desc')
const keyword = ref('')

const trendMetric = ref('gpu_util')
const trendRange = ref('6h')
const trendData = ref({ series: [], unit: '%' })

const QUICK_FILTERS = [
  { key: 'all', label: '全部' },
  { key: 'idle', label: '仅空闲卡' },
  { key: 'free16', label: '空闲 ≥ 16G' },
  { key: 'free24', label: '空闲 ≥ 24G' },
  { key: 'mine', label: '我的任务' },
]

const unconfiguredCount = computed(() =>
  store.hosts.filter((h) => !h.has_credential).length
)

function idleOf(h) {
  if (h.status !== 'online') return []
  return (h.snapshot?.gpus || []).filter((g) => isGpuIdle(g))
}

const bestIdleNode = computed(() => {
  const candidates = store.hosts
    .map((h) => {
      const idleGpus = idleOf(h)
      if (!idleGpus.length) return null
      const maxFree = Math.max(...idleGpus.map((g) => gpuFreeBytes(g)))
      return { host: h, idleGpus, maxFree }
    })
    .filter(Boolean)
    .sort((a, b) => b.idleGpus.length - a.idleGpus.length || b.maxFree - a.maxFree)
  return candidates[0] || null
})

// ---- Chart 1: GPU Allocation Donut ----
const donutOption = computed(() => {
  const dark = store.theme === 'dark'
  const st = clusterStats.value
  const others = Math.max(0, st.totalGpus - st.idleGpus - st.myGpus)
  const textPrimary = dark ? '#E8EEF7' : '#1E293B'
  const textSub = dark ? '#8A9BB5' : '#64748B'
  const data = [
    { value: st.idleGpus, name: '空闲可用', itemStyle: { color: '#10B981' } },
    { value: st.myGpus, name: '我的任务', itemStyle: { color: '#0EA5E9' } },
    { value: others, name: '他人占用', itemStyle: { color: '#F59E0B' } },
  ].filter((d) => d.value > 0)

  return {
    animation: true,
    tooltip: {
      trigger: 'item',
      formatter: '{b}: <b>{c} 卡</b> ({d}%)',
      backgroundColor: dark ? '#1A2840' : '#FFFFFF',
      borderColor: dark ? '#344A70' : '#DCE8F3',
      textStyle: { color: textPrimary, fontSize: 12 },
    },
    legend: {
      bottom: 0,
      icon: 'circle',
      itemWidth: 8,
      itemHeight: 8,
      textStyle: { color: textSub, fontSize: 11 },
    },
    title: {
      text: `${st.idleGpus}/${st.totalGpus}`,
      subtext: '空闲显卡',
      left: 'center',
      top: '33%',
      textStyle: { fontSize: 22, fontWeight: 700, color: '#10B981' },
      subtextStyle: { fontSize: 11, color: textSub },
      itemGap: 2,
    },
    series: [
      {
        type: 'pie',
        radius: ['58%', '78%'],
        center: ['50%', '43%'],
        avoidLabelOverlap: false,
        itemStyle: {
          borderRadius: 6,
          borderColor: dark ? '#162235' : '#FFFFFF',
          borderWidth: 2,
        },
        label: { show: false },
        data,
      },
    ],
  }
})

// ---- Chart 2: Per-Node VRAM & Util Bar ----
const nodeCompareOption = computed(() => {
  const dark = store.theme === 'dark'
  const textSub = dark ? '#8A9BB5' : '#64748B'
  const gridLine = dark ? 'rgba(52,74,112,0.4)' : 'rgba(203,213,225,0.6)'
  const names = store.hosts.map((h) => h.name)
  const vramPcts = store.hosts.map((h) => {
    const gs = h.snapshot?.gpus || []
    const tot = gs.reduce((s, g) => s + (g.mem_total || 0), 0)
    const used = gs.reduce((s, g) => s + (g.mem_used || 0), 0)
    return tot > 0 ? Math.round((100 * used) / tot) : 0
  })
  const utilAvgs = store.hosts.map((h) => {
    const gs = (h.snapshot?.gpus || []).filter((g) => g.util != null)
    return gs.length ? Math.round(gs.reduce((s, g) => s + g.util, 0) / gs.length) : 0
  })

  return {
    animation: true,
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      backgroundColor: dark ? '#1A2840' : '#FFFFFF',
      borderColor: dark ? '#344A70' : '#DCE8F3',
      textStyle: { color: dark ? '#E8EEF7' : '#1E293B', fontSize: 12 },
    },
    legend: {
      top: 0,
      left: 0,
      icon: 'roundRect',
      itemWidth: 10,
      itemHeight: 6,
      textStyle: { color: textSub, fontSize: 11 },
    },
    grid: { left: 36, right: 12, top: 32, bottom: 24 },
    xAxis: {
      type: 'category',
      data: names,
      axisLine: { lineStyle: { color: gridLine } },
      axisTick: { show: false },
      axisLabel: { color: textSub, fontSize: 12, fontWeight: 600 },
    },
    yAxis: {
      type: 'value',
      max: 100,
      axisLabel: { color: textSub, fontSize: 11, formatter: '{value}%' },
      splitLine: { lineStyle: { color: gridLine, type: 'dashed' } },
    },
    series: [
      {
        name: '显存占比',
        type: 'bar',
        barMaxWidth: 18,
        itemStyle: { color: '#0EA5E9', borderRadius: [6, 6, 0, 0] },
        data: vramPcts,
      },
      {
        name: '平均算力',
        type: 'bar',
        barMaxWidth: 18,
        itemStyle: { color: '#10B981', borderRadius: [6, 6, 0, 0] },
        data: utilAvgs,
      },
    ],
  }
})

// ---- Chart 3 (View 3): Thermal & Power Horizontal Bar across all GPUs ----
const thermalBarOption = computed(() => {
  const dark = store.theme === 'dark'
  const textSub = dark ? '#8A9BB5' : '#64748B'
  const gridLine = dark ? 'rgba(52,74,112,0.4)' : 'rgba(203,213,225,0.6)'
  const items = filteredGpus.value.slice().sort((a, b) => (a.gpu.temp ?? 0) - (b.gpu.temp ?? 0))
  const labels = items.map((x) => `${x.host.name} · GPU ${x.gpu.index} (${shortGpuName(x.gpu.name)})`)

  return {
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      backgroundColor: dark ? '#1A2840' : '#FFFFFF',
      borderColor: dark ? '#344A70' : '#DCE8F3',
      textStyle: { color: dark ? '#E8EEF7' : '#1E293B', fontSize: 12 },
    },
    legend: {
      top: 0,
      textStyle: { color: textSub, fontSize: 12 },
    },
    grid: { left: 195, right: 32, top: 34, bottom: 24 },
    xAxis: [
      {
        type: 'value',
        name: '°C / %',
        max: 100,
        axisLabel: { color: textSub, fontSize: 11 },
        splitLine: { lineStyle: { color: gridLine, type: 'dashed' } },
      },
    ],
    yAxis: {
      type: 'category',
      data: labels,
      axisLine: { lineStyle: { color: gridLine } },
      axisLabel: { color: textSub, fontSize: 11.5 },
    },
    series: [
      {
        name: '温度 (°C)',
        type: 'bar',
        color: '#F59E0B',
        barGap: '15%',
        barMaxWidth: 10,
        itemStyle: {
          borderRadius: [0, 5, 5, 0],
          color: (p) => {
            const v = p.value || 0
            if (v >= 82) return '#F43F5E'
            if (v >= 68) return '#F59E0B'
            return '#10B981'
          },
        },
        data: items.map((x) => Math.round(x.gpu.temp || 0)),
      },
      {
        name: '显存 (%)',
        type: 'bar',
        barMaxWidth: 10,
        itemStyle: { color: '#0EA5E9', borderRadius: [0, 5, 5, 0] },
        data: items.map((x) => memPct(x.gpu)),
      },
    ],
  }
})

function onNodeBarClick(params) {
  const h = store.hosts.find((x) => x.name === params.name)
  if (h) router.push(`/host/${h.id}`)
}

function onThermalClick(params) {
  const name = String(params.name || '').split(' · ')[0]
  const h = store.hosts.find((x) => x.name === name)
  if (h) router.push(`/host/${h.id}`)
}

async function loadTrend() {
  try {
    trendData.value = await get('/api/hosts/cluster/trend', {
      metric: trendMetric.value,
      range: trendRange.value,
    })
  } catch { /* ignore */ }
}

function matchesKeyword(h, g = null) {
  const q = keyword.value.trim().toLowerCase()
  if (!q) return true
  const hay = [
    h.name,
    h.ip,
    h.note,
    g ? g.name : (h.snapshot?.gpus || []).map((x) => x.name).join(' '),
    ...(h.snapshot?.gpu_procs || [])
      .filter((p) => !g || p.gpu_index === g.index)
      .flatMap((p) => [p.user, p.cmd, p.cwd]),
  ]
    .filter(Boolean)
    .join(' ')
    .toLowerCase()
  return hay.includes(q)
}

function gpuPassesQuick(h, g) {
  const freeGb = gpuFreeBytes(g) / (1024 ** 3)
  if (quickFilter.value === 'idle') return h.status === 'online' && isGpuIdle(g)
  if (quickFilter.value === 'free16') return h.status === 'online' && freeGb >= 16
  if (quickFilter.value === 'free24') return h.status === 'online' && freeGb >= 24
  if (quickFilter.value === 'mine') {
    return (h.snapshot?.gpu_procs || []).some((p) => p.gpu_index === g.index && p.is_mine)
  }
  return true
}

const filteredHosts = computed(() =>
  store.hosts.filter((h) => {
    if (!matchesKeyword(h)) return false
    if (quickFilter.value === 'all') return true
    return (h.snapshot?.gpus || []).some((g) => gpuPassesQuick(h, g))
  })
)

const filteredGpus = computed(() => {
  const list = []
  for (const h of store.hosts) {
    for (const g of h.snapshot?.gpus || []) {
      if (!gpuPassesQuick(h, g)) continue
      if (!matchesKeyword(h, g)) continue
      list.push({ host: h, gpu: g, free: gpuFreeBytes(g) })
    }
  }
  list.sort((a, b) => {
    if (gpuSort.value === 'free_desc') return b.free - a.free || (a.gpu.util ?? 100) - (b.gpu.util ?? 100)
    if (gpuSort.value === 'util_asc') return (a.gpu.util ?? 999) - (b.gpu.util ?? 999) || b.free - a.free
    if (gpuSort.value === 'temp_asc') return (a.gpu.temp ?? 999) - (b.gpu.temp ?? 999)
    return a.host.name.localeCompare(b.host.name) || a.gpu.index - b.gpu.index
  })
  return list
})

function statusPillClass(s) {
  if (s === 'online') return 'pill-idle'
  if (s === 'error') return 'pill-hot'
  return 'pill-muted'
}

async function copyHostIdle(host, gpus) {
  const val = `CUDA_VISIBLE_DEVICES=${gpus.map((g) => g.index).join(',')}`
  try {
    await copyText(val)
    ElMessage.success(`已复制 ${host.name} 空闲卡：${val}`)
  } catch {
    ElMessage.error('复制失败')
  }
}

function resetFilters() {
  quickFilter.value = 'all'
  keyword.value = ''
}

onMounted(loadTrend)
</script>

<style scoped>
.dash {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

/* Visual Analytics Hero */
.charts-hero {
  display: grid;
  grid-template-columns: 270px 1fr 1.35fr;
  gap: 14px;
}

.chart-card {
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.cc-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.cc-title {
  font-size: 13.5px;
  font-weight: 700;
  color: var(--text-primary);
}

.cc-controls {
  display: flex;
  align-items: center;
  gap: 6px;
}

.quick-pick {
  margin-top: auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding-top: 8px;
  border-top: 1px dashed var(--border-subtle);
}

.qp-copy {
  flex: 1;
  min-width: 0;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 9px;
  border-radius: 999px;
  border: 1px dashed rgba(16, 185, 129, 0.45);
  background: var(--accent-idle-soft);
  color: var(--accent-idle);
  font-size: 11.5px;
  font-weight: 600;
  cursor: pointer;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.qp-copy:hover {
  background: var(--accent-idle);
  color: #fff;
}

/* KPI Strip */
.kpi-row {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

.kpi-pill {
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: 14px;
  padding: 12px 14px;
  box-shadow: var(--shadow-card);
  display: flex;
  align-items: center;
  gap: 11px;
  text-align: left;
  color: inherit;
}

.kpi-pill.clickable {
  cursor: pointer;
  transition: border-color 150ms ease, transform 150ms ease;
}

.kpi-pill.clickable:hover {
  border-color: var(--border-accent);
  transform: translateY(-1px);
}

.kpi-ico {
  width: 36px;
  height: 36px;
  border-radius: 10px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.kpi-ico.sky { background: var(--accent-primary-soft); color: var(--accent-primary); }
.kpi-ico.mint { background: var(--accent-idle-soft); color: var(--accent-idle); }
.kpi-ico.rose { background: var(--accent-hot-soft); color: var(--accent-hot); }
.kpi-ico.violet { background: var(--accent-violet-soft); color: var(--accent-violet); }

.kpi-body {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.kpi-k {
  font-size: 11.5px;
  color: var(--text-muted);
}

.kpi-v {
  font-size: 20px;
  font-weight: 700;
  color: var(--text-primary);
  line-height: 1.2;
}

.kpi-v small {
  font-size: 12px;
  font-weight: 500;
  color: var(--text-muted);
}

.cred-strip {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 15px;
  border-radius: 12px;
  background: var(--accent-load-soft);
  border: 1px solid rgba(245, 158, 11, 0.28);
  color: var(--text-primary);
  font-size: 13px;
}

.cred-strip span { flex: 1; }

/* Filter Bar */
.filter-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.segmented {
  display: inline-flex;
  padding: 3px;
  border-radius: 10px;
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  box-shadow: var(--shadow-card);
}

.segmented button {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 12px;
  border-radius: 7px;
  border: none;
  background: transparent;
  color: var(--text-secondary);
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
}

.segmented button.active {
  background: var(--accent-primary-soft);
  color: var(--accent-primary);
}

.seg-num {
  font-size: 11px;
  padding: 0 5px;
  border-radius: 99px;
  background: var(--bg-elevated);
}

.quick-pills {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}

.q-pill {
  padding: 5px 12px;
  border-radius: 999px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-secondary);
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
}

.q-pill:hover {
  border-color: var(--border-strong);
  color: var(--text-primary);
}

.q-pill.active {
  border-color: var(--border-accent);
  background: var(--accent-primary-soft);
  color: var(--accent-primary);
  font-weight: 600;
}

.spacer { flex: 1; }

/* Nodes Grid */
.nodes-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(510px, 1fr));
  gap: 16px;
}

.node-card {
  display: flex;
  flex-direction: column;
  overflow: hidden;
  transition: border-color 160ms ease, box-shadow 160ms ease;
}

.node-card:hover {
  border-color: var(--border-strong);
  box-shadow: var(--shadow-lift);
}

.nc-head {
  padding: 13px 16px;
  border-bottom: 1px solid var(--border-subtle);
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.nc-ident {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  cursor: pointer;
  min-width: 0;
  flex: 1;
}

.nc-ident .beacon { margin-top: 6px; }
.nc-titles { min-width: 0; }

.nc-row1 {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}

.nc-name {
  font-family: var(--font-display);
  font-size: 18px;
  font-weight: 700;
}

.nc-ip {
  font-size: 12px;
  color: var(--text-muted);
}

.nc-note {
  font-size: 11.5px;
  color: var(--text-muted);
  margin-top: 2px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.nc-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.act-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 30px;
  padding: 0 10px;
  border-radius: 8px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-secondary);
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
}

.act-btn:hover {
  border-color: var(--border-strong);
  color: var(--text-primary);
  background: var(--bg-hover);
}

.act-btn.primary {
  background: var(--accent-primary-soft);
  border-color: var(--border-accent);
  color: var(--accent-primary);
  font-weight: 600;
}

.act-btn.primary:hover {
  background: var(--accent-primary);
  color: #fff;
}

.act-btn.ghost {
  border-style: dashed;
  color: var(--accent-idle);
}

.nc-body {
  padding: 14px 16px;
  flex: 1;
}

.nc-empty { padding: 6px 0; }

.nc-foot {
  padding: 9px 16px;
  background: var(--bg-elevated);
  border-top: 1px solid var(--border-subtle);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
  color: var(--text-muted);
}

.nf-left, .nf-right {
  display: flex;
  align-items: center;
  gap: 6px;
}

.nf-left b { color: var(--text-primary); }

.link-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  border: none;
  background: transparent;
  color: var(--accent-primary);
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  padding: 0;
}

.matrix-panel { padding: 16px; }

.matrix-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 12px;
}

.matrix-cell {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.mc-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 2px;
}

.mc-host {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  border: none;
  background: transparent;
  color: var(--text-primary);
  font-size: 12.5px;
  cursor: pointer;
  padding: 0;
}

.mc-term {
  width: 24px;
  height: 24px;
  border-radius: 6px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-muted);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}

.empty-state {
  grid-column: 1 / -1;
  padding: 44px 20px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  color: var(--text-muted);
}

.small { font-size: 11.5px; }
.muted { color: var(--text-muted); }

@media (max-width: 1160px) {
  .charts-hero {
    grid-template-columns: 1fr 1fr;
  }
  .trend-card {
    grid-column: 1 / -1;
  }
  .kpi-row {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 680px) {
  .charts-hero, .kpi-row, .nodes-grid {
    grid-template-columns: 1fr;
  }
}
</style>
