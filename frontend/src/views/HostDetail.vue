<template>
  <div class="detail">
    <!-- Top Host Switcher & Actions -->
    <div class="detail-top">
      <div class="host-pills">
        <button class="back-btn" @click="$router.push('/')" title="返回总览">
          <Icon name="arrow-left" :size="15" />
        </button>
        <button
          v-for="h in store.hosts"
          :key="h.id"
          class="hp-item"
          :class="{ active: h.id === id }"
          @click="$router.push(`/host/${h.id}`)"
        >
          <span class="beacon" :class="h.status" />
          <span>{{ h.name }}</span>
        </button>
      </div>

      <div class="top-actions">
        <el-button
          v-if="isAdmin"
          size="small"
          :loading="collecting"
          @click="triggerCollect('fast')"
        >
          立即采集
        </el-button>
        <el-button size="small" type="primary" @click="$router.push(`/host/${id}/terminal`)">
          <Icon name="terminal" :size="14" style="margin-right: 5px" /> 打开终端
        </el-button>
        <el-button size="small" @click="$router.push(`/host/${id}/files`)">
          <Icon name="folder" :size="14" style="margin-right: 5px" /> 文件管理
        </el-button>
        <el-button size="small" :loading="loading" @click="refreshAll">刷新</el-button>
      </div>
    </div>

    <el-alert v-if="error" type="error" :title="error" show-icon :closable="false" />

    <!-- Hardware Spec & Status Card -->
    <section v-if="host" class="panel">
      <div class="panel-head">
        <div class="spec-ident">
          <span class="beacon" :class="[host.status, host.status === 'online' ? 'pulse' : '']" />
          <span class="spec-name">{{ host.name }}</span>
          <span class="pill" :class="host.status === 'online' ? 'pill-idle' : host.status === 'error' ? 'pill-hot' : 'pill-muted'">
            {{ STATUS_TEXT[host.status] || host.status }}
          </span>
          <span class="mono muted">{{ host.ip }}:{{ host.ssh_port }}</span>
          <span v-if="host.note" class="muted">· {{ host.note }}</span>
        </div>
        <div class="spec-meta num">
          <span v-if="snap?.clock_skew" class="pill pill-load">
            时钟偏差 {{ Math.round(snap.clock_skew) }}s
          </span>
          <span>探活 {{ host.last_probe_at ? fmtRel(host.last_probe_at) : '—' }}</span>
          <span class="sep">·</span>
          <span>采集 {{ fmtRel(host.last_seen_at) }}</span>
        </div>
      </div>

      <div class="panel-body">
        <div v-if="snap" class="hw-specs">
          <div class="hw-item">
            <span class="hw-k">主机名</span>
            <span class="hw-v mono">{{ snap.host || '-' }}</span>
          </div>
          <div class="hw-item wide">
            <span class="hw-k">CPU 型号</span>
            <span class="hw-v" :title="snap.cpu?.model || ''">
              {{ snap.cpu?.model || '-' }}
              <b v-if="snap.cpu?.cores" class="num">({{ snap.cpu.cores }} 核)</b>
            </span>
          </div>
          <div class="hw-item">
            <span class="hw-k">物理内存 / Swap</span>
            <span class="hw-v num">
              {{ fmtBytes(snap.mem?.used) }} / {{ fmtBytes(snap.mem?.total) }}
              <span v-if="snap.mem?.swap_total" class="muted">
                (Swap {{ fmtBytes(snap.mem.swap_used) }}/{{ fmtBytes(snap.mem.swap_total) }})
              </span>
            </span>
          </div>
          <div class="hw-item">
            <span class="hw-k">运行时长</span>
            <span class="hw-v num">{{ fmtDuration(snap.uptime) }}</span>
          </div>
        </div>

        <HostSummary :host="host" :compact="false" :show-storage="false" />

        <el-alert
          v-if="snap && (snap.errors || []).length"
          type="warning"
          :closable="false"
          style="margin-top: 12px"
          :title="'采集警告：' + snap.errors.join('; ')"
        />
      </div>
    </section>

    <!-- Multi-Chart Telemetry Suite -->
    <section class="panel">
      <div class="panel-head">
        <div class="panel-title">
          <Icon name="activity" :size="16" />
          <span>历史遥测曲线</span>
          <span class="pill pill-muted num">
            {{ range === '7d' || range === '30d' ? '5m 降采样' : '60s 原始粒度' }}
          </span>
        </div>
        <div class="chart-controls">
          <div class="segmented">
            <button :class="{ active: chartMode === 'gpu4' }" @click="setChartMode('gpu4')">GPU 四联</button>
            <button :class="{ active: chartMode === 'host4' }" @click="setChartMode('host4')">主机四联</button>
            <button :class="{ active: chartMode === 'single' }" @click="setChartMode('single')">单图精查</button>
          </div>
          <el-select
            v-if="chartMode === 'single'"
            v-model="singleMetric"
            size="small"
            style="width: 170px"
            @change="loadCharts"
          >
            <el-option v-for="m in ALL_METRICS" :key="m.value" :label="m.label" :value="m.value" />
          </el-select>
          <el-radio-group v-model="range" size="small" @change="loadCharts">
            <el-radio-button v-for="r in RANGES" :key="r" :value="r">{{ r }}</el-radio-button>
          </el-radio-group>
        </div>
      </div>

      <div class="panel-body">
        <div v-if="chartMode === 'single'">
          <LineChart
            :series="charts[singleMetric]?.series || []"
            :unit="charts[singleMetric]?.unit || ''"
            :height="340"
            :zoom="true"
          />
        </div>
        <div v-else class="quad-grid">
          <div v-for="m in activeQuad" :key="m.value" class="quad-card">
            <div class="quad-head">
              <span>{{ m.label }}</span>
              <button class="expand-btn" title="单图放大" @click="expandMetric(m.value)">
                <Icon name="maximize" :size="13" />
              </button>
            </div>
            <LineChart
              :series="charts[m.value]?.series || []"
              :unit="charts[m.value]?.unit || ''"
              :height="220"
            />
          </div>
        </div>
      </div>
    </section>

    <!-- GPU Processes on This Host -->
    <section class="panel">
      <div class="panel-head">
        <span class="panel-title">
          <Icon name="gpu" :size="16" />
          <span>GPU 进程</span>
          <span class="pill pill-primary num">{{ procs.length }}</span>
        </span>
        <div class="chart-controls">
          <el-input
            v-model="procSearch"
            size="small"
            clearable
            placeholder="过滤用户 / PID / 命令…"
            style="width: 200px"
          />
          <el-checkbox v-model="onlyMine" size="small" border>只看我的</el-checkbox>
        </div>
      </div>
      <div class="panel-body table-pad">
        <el-table :data="procs" size="small" empty-text="当前没有 GPU 进程">
          <el-table-column label="GPU" width="76">
            <template #default="{ row }">
              <span class="pill pill-muted mono">{{ row.gpu_index ?? '-' }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="pid" label="PID" width="84">
            <template #default="{ row }"><span class="mono">{{ row.pid }}</span></template>
          </el-table-column>
          <el-table-column label="用户" width="120">
            <template #default="{ row }">
              {{ row.user || '-' }}
              <span v-if="row.is_mine" class="pill pill-primary" style="margin-left: 4px">我</span>
            </template>
          </el-table-column>
          <el-table-column label="显存" width="105">
            <template #default="{ row }"><b class="num">{{ fmtBytes(row.mem) }}</b></template>
          </el-table-column>
          <el-table-column label="RSS" width="90">
            <template #default="{ row }"><span class="num muted">{{ fmtBytes(row.rss) }}</span></template>
          </el-table-column>
          <el-table-column label="已运行" width="105">
            <template #default="{ row }"><span class="num">{{ fmtDuration(row.etime) }}</span></template>
          </el-table-column>
          <el-table-column label="命令 / 工作目录" min-width="260">
            <template #default="{ row }">
              <div class="mono cmd-line" :title="row.cmd || ''">
                {{ row.cmd || (row.hidden ? '(无法读取进程信息)' : '-') }}
              </div>
              <div v-if="row.cwd" class="mono cwd-line" :title="row.cwd">cwd: {{ row.cwd }}</div>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="145" fixed="right">
            <template #default="{ row }">
              <el-button v-if="row.cmd" link type="primary" size="small" @click="copyCmd(row.cmd)">复制</el-button>
              <el-dropdown
                v-if="row.is_mine"
                trigger="click"
                @command="(sig) => killProc(row, sig)"
              >
                <el-button link type="danger" size="small" :loading="killingPid === row.pid">终止 ▾</el-button>
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item command="TERM">SIGTERM（温和停止）</el-dropdown-item>
                    <el-dropdown-item command="KILL" divided>SIGKILL（强制 -9）</el-dropdown-item>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <!-- Disks, Storage & Sessions -->
    <div class="two-col">
      <section v-if="snap" class="panel">
        <div class="panel-head">
          <span class="panel-title">
            <Icon name="disk" :size="16" />
            <span>磁盘挂载点</span>
          </span>
        </div>
        <div class="panel-body table-pad">
          <el-table :data="snap.disks || []" size="small">
            <el-table-column prop="mount" label="挂载点" min-width="100">
              <template #default="{ row }">
                <span class="mono">{{ row.mount }}</span>
                <span v-if="row.remote" class="pill pill-muted" style="margin-left: 5px">网络</span>
              </template>
            </el-table-column>
            <el-table-column prop="fstype" label="类型" width="76" />
            <el-table-column label="已用 / 总量" min-width="145">
              <template #default="{ row }">
                <span class="num">{{ fmtBytes(row.used) }} / {{ fmtBytes(row.total) }}</span>
              </template>
            </el-table-column>
            <el-table-column label="使用率" width="130">
              <template #default="{ row }">
                <div class="mini-pct">
                  <div class="mp-track">
                    <div
                      class="mp-fill"
                      :style="{ width: Math.min(100, Math.round(row.pct || 0)) + '%', background: diskStatus(row.pct) }"
                    />
                  </div>
                  <span class="num">{{ row.pct != null ? row.pct.toFixed(0) + '%' : '-' }}</span>
                </div>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </section>

      <section class="panel">
        <div class="panel-head">
          <span class="panel-title">
            <Icon name="folder" :size="16" />
            <span>用户目录存储分布</span>
            <span v-if="storage?.ts" class="muted small num">{{ fmtTime(storage.ts) }}</span>
          </span>
          <el-button
            v-if="isAdmin"
            size="small"
            :loading="scanningStorage"
            @click="triggerCollect('storage')"
          >
            扫描存储
          </el-button>
        </div>
        <div class="panel-body">
          <EChartBox
            v-if="storageDirs.length"
            :option="storageChartOption"
            :height="200"
            style="margin-bottom: 10px"
          />
          <el-table :data="storageDirs" size="small" empty-text="尚无存储扫描记录（每 6 小时自动扫描）">
            <el-table-column prop="user" label="用户" width="120" />
            <el-table-column prop="path" label="目录" min-width="150" show-overflow-tooltip>
              <template #default="{ row }"><span class="mono">{{ row.path }}</span></template>
            </el-table-column>
            <el-table-column label="占用" width="145">
              <template #default="{ row }">
                <div class="mini-pct">
                  <div class="mp-track">
                    <div
                      class="mp-fill"
                      :style="{ width: Math.min(100, Math.round((100 * (row.bytes || 0)) / maxStorage)) + '%', background: 'var(--accent-violet)' }"
                    />
                  </div>
                  <span class="num">{{ row.ok ? fmtBytes(row.bytes) : '失败' }}</span>
                </div>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </section>
    </div>

    <!-- Active SSH Sessions -->
    <section v-if="snap && (snap.sessions || []).length" class="panel">
      <div class="panel-head">
        <span class="panel-title">
          <Icon name="users" :size="16" />
          <span>当前登录会话</span>
          <span class="pill pill-muted num">{{ snap.sessions.length }}</span>
        </span>
      </div>
      <div class="panel-body table-pad">
        <el-table :data="snap.sessions" size="small">
          <el-table-column prop="user" label="用户" width="140" />
          <el-table-column prop="tty" label="终端" width="110">
            <template #default="{ row }"><span class="mono">{{ row.tty }}</span></template>
          </el-table-column>
          <el-table-column prop="since" label="登录时间" min-width="170">
            <template #default="{ row }"><span class="num">{{ row.since || '-' }}</span></template>
          </el-table-column>
          <el-table-column prop="from" label="来源地址" min-width="150">
            <template #default="{ row }"><span class="mono">{{ row.from || '-' }}</span></template>
          </el-table-column>
        </el-table>
      </div>
    </section>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { get, post } from '../api'
import {
  copyText,
  diskStatus,
  fmtBytes,
  fmtDuration,
  fmtRel,
  fmtTime,
  STATUS_TEXT,
} from '../format'
import { refreshHosts, store } from '../store'
import EChartBox from '../components/EChartBox.vue'
import HostSummary from '../components/HostSummary.vue'
import Icon from '../components/Icon.vue'
import LineChart from '../components/LineChart.vue'

const route = useRoute()
const id = computed(() => Number(route.params.id))
const isAdmin = computed(() => !!store.user?.is_admin)

const host = ref(null)
const loading = ref(false)
const collecting = ref(false)
const scanningStorage = ref(false)
const error = ref('')

const chartMode = ref('gpu4')
const singleMetric = ref('gpu_util')
const range = ref('6h')
const charts = reactive({})
const onlyMine = ref(false)
const procSearch = ref('')
const killingPid = ref(null)

const GPU_QUAD = [
  { value: 'gpu_util', label: 'GPU 利用率 (%)' },
  { value: 'gpu_mem', label: 'GPU 显存占用' },
  { value: 'gpu_temp', label: 'GPU 温度 (°C)' },
  { value: 'gpu_power', label: 'GPU 功耗 (W)' },
]
const HOST_QUAD = [
  { value: 'cpu', label: 'CPU 使用率 (%)' },
  { value: 'mem', label: '物理内存使用' },
  { value: 'load1', label: '系统负载 (1m)' },
  { value: 'disk_pct', label: '磁盘使用率 (%)' },
]
const ALL_METRICS = [
  ...GPU_QUAD,
  ...HOST_QUAD,
  { value: 'disk_used', label: '磁盘使用量' },
]
const RANGES = ['1h', '6h', '24h', '7d', '30d']

const activeQuad = computed(() => (chartMode.value === 'gpu4' ? GPU_QUAD : HOST_QUAD))
const snap = computed(() => host.value?.snapshot || null)
const storage = computed(() => host.value?.storage || null)
const storageDirs = computed(() =>
  (storage.value?.dirs || []).slice().sort((a, b) => (b.bytes || 0) - (a.bytes || 0))
)
const maxStorage = computed(() => Math.max(1, ...storageDirs.value.map((s) => s.bytes || 0)))

const STORAGE_COLORS = ['#0EA5E9', '#10B981', '#8B5CF6', '#F59E0B', '#F43F5E', '#14B8A6', '#EC4899']
const storageChartOption = computed(() => {
  const dark = store.theme === 'dark'
  const textSub = dark ? '#8A9BB5' : '#64748B'
  const items = storageDirs.value.filter((d) => d.ok && d.bytes > 0).slice(0, 8)
  const total = items.reduce((s, d) => s + d.bytes, 0)
  return {
    tooltip: {
      trigger: 'item',
      backgroundColor: dark ? '#1A2840' : '#FFFFFF',
      borderColor: dark ? '#344A70' : '#DCE8F3',
      textStyle: { color: dark ? '#E8EEF7' : '#1E293B', fontSize: 12 },
      formatter: (p) => `<b>${p.name}</b>：${fmtBytes(p.data.rawBytes)} (${p.percent}%)`,
    },
    legend: {
      bottom: 0,
      icon: 'circle',
      itemWidth: 8,
      itemHeight: 8,
      textStyle: { color: textSub, fontSize: 11 },
    },
    title: {
      text: fmtBytes(total),
      subtext: '已扫描总计',
      left: 'center',
      top: '34%',
      textStyle: { fontSize: 15, fontWeight: 700, color: dark ? '#E8EEF7' : '#1E293B' },
      subtextStyle: { fontSize: 10.5, color: textSub },
    },
    series: [
      {
        type: 'pie',
        radius: ['52%', '76%'],
        center: ['50%', '44%'],
        itemStyle: {
          borderRadius: 5,
          borderColor: dark ? '#162235' : '#FFFFFF',
          borderWidth: 2,
        },
        label: { show: false },
        data: items.map((d, i) => ({
          name: d.user,
          value: Number((d.bytes / (1024 ** 3)).toFixed(1)),
          rawBytes: d.bytes,
          itemStyle: { color: STORAGE_COLORS[i % STORAGE_COLORS.length] },
        })),
      },
    ],
  }
})

const procs = computed(() => {
  const q = procSearch.value.trim().toLowerCase()
  return (snap.value?.gpu_procs || []).filter((p) => {
    if (onlyMine.value && !p.is_mine) return false
    if (q) {
      const hay = [p.user, p.pid, p.cmd, p.cwd].filter(Boolean).join(' ').toLowerCase()
      if (!hay.includes(q)) return false
    }
    return true
  })
})

let timer = null

async function refreshSnapshot() {
  loading.value = true
  try {
    const r = await get(`/api/hosts/${id.value}/snapshot`)
    const meta = store.hosts.find((h) => h.id === id.value) ||
      (await refreshHosts(true)).find((h) => h.id === id.value)
    host.value = { ...(meta || { id: id.value, name: `#${id.value}` }), snapshot: r.snapshot, storage: r.storage }
    error.value = ''
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}

async function loadCharts() {
  const metricsToLoad =
    chartMode.value === 'single'
      ? [singleMetric.value]
      : activeQuad.value.map((m) => m.value)
  try {
    const res = await Promise.all(
      metricsToLoad.map((m) =>
        get(`/api/hosts/${id.value}/history`, { metric: m, range: range.value })
      )
    )
    res.forEach((data, i) => {
      charts[metricsToLoad[i]] = data
    })
  } catch (e) {
    error.value = e.message
  }
}

function setChartMode(mode) {
  chartMode.value = mode
  loadCharts()
}

function expandMetric(m) {
  singleMetric.value = m
  chartMode.value = 'single'
  loadCharts()
}

async function refreshAll() {
  await Promise.all([refreshSnapshot(), loadCharts()])
}

async function triggerCollect(mode) {
  if (mode === 'storage') scanningStorage.value = true
  else collecting.value = true
  try {
    const r = await post(`/api/admin/hosts/${id.value}/collect`, null, { mode })
    if (r.errors?.length) ElMessage.warning('已完成，但有警告：' + r.errors.join('; '))
    else ElMessage.success(mode === 'storage' ? '存储扫描完成' : '采集完成')
    await refreshAll()
    refreshHosts(true).catch(() => {})
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    collecting.value = false
    scanningStorage.value = false
  }
}

async function copyCmd(cmd) {
  try {
    await copyText(cmd)
    ElMessage.success('已复制命令行')
  } catch {
    ElMessage.error('复制失败')
  }
}

async function killProc(row, signal) {
  try {
    await ElMessageBox.confirm(
      `确认向本机进程 PID ${row.pid} 发送 SIG${signal}？将使用你自己的 SSH 凭据执行。`,
      '终止 GPU 进程',
      { type: 'warning', confirmButtonText: '确认终止', confirmButtonClass: 'el-button--danger' }
    )
    killingPid.value = row.pid
    await post(`/api/hosts/${id.value}/processes/${row.pid}/kill`, { signal })
    ElMessage.success(`已发送 SIG${signal}`)
    setTimeout(refreshSnapshot, 1500)
  } catch (e) {
    if (e !== 'cancel' && e !== 'close' && e?.message) ElMessage.error(e.message)
  } finally {
    killingPid.value = null
  }
}

watch(id, () => {
  refreshAll()
})

onMounted(() => {
  refreshAll()
  timer = setInterval(refreshSnapshot, 15000)
})

onBeforeUnmount(() => clearInterval(timer))
</script>

<style scoped>
.detail {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.detail-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.host-pills {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.back-btn {
  width: 32px;
  height: 32px;
  border-radius: 8px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-secondary);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}

.back-btn:hover {
  color: var(--text-primary);
  border-color: var(--border-strong);
}

.hp-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 32px;
  padding: 0 11px;
  border-radius: 8px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-secondary);
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
}

.hp-item:hover {
  border-color: var(--border-strong);
  color: var(--text-primary);
}

.hp-item.active {
  background: var(--accent-primary-soft);
  border-color: var(--border-accent);
  color: var(--accent-primary);
}

.top-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.spec-ident {
  display: flex;
  align-items: center;
  gap: 9px;
  flex-wrap: wrap;
}

.spec-name {
  font-family: var(--font-display);
  font-size: 20px;
  font-weight: 700;
}

.spec-meta {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 12px;
  color: var(--text-muted);
}

.hw-specs {
  display: grid;
  grid-template-columns: 0.75fr 1.55fr 1.35fr 0.65fr;
  gap: 10px;
  margin-bottom: 14px;
}

.hw-item {
  padding: 9px 12px;
  border-radius: 9px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.hw-k {
  font-size: 11px;
  color: var(--text-muted);
}

.hw-v {
  font-size: 12.5px;
  color: var(--text-primary);
  font-weight: 500;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.chart-controls {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.segmented {
  display: inline-flex;
  padding: 2px;
  border-radius: 8px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
}

.segmented button {
  padding: 4px 10px;
  border-radius: 6px;
  border: none;
  background: transparent;
  color: var(--text-secondary);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.segmented button.active {
  background: var(--accent-primary-soft);
  color: var(--accent-primary);
}

.quad-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.quad-card {
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  border-radius: 11px;
  padding: 12px 14px 8px;
}

.quad-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-primary);
  margin-bottom: 4px;
}

.expand-btn {
  width: 24px;
  height: 24px;
  border-radius: 6px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--text-muted);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}

.expand-btn:hover {
  border-color: var(--border-subtle);
  background: var(--bg-surface);
  color: var(--accent-primary);
}

.table-pad {
  padding: 0 0 8px;
}

.cmd-line {
  font-size: 12px;
  color: var(--text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 480px;
}

.cwd-line {
  font-size: 11px;
  color: var(--text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 480px;
}

.two-col {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.mini-pct {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
}

.mp-track {
  flex: 1;
  height: 6px;
  border-radius: 99px;
  background: var(--bg-inset);
  overflow: hidden;
}

.mp-fill {
  height: 100%;
  border-radius: 99px;
}

.small { font-size: 11.5px; font-weight: 400; }
.sep { color: var(--text-faint); }
.muted { color: var(--text-muted); }

@media (max-width: 1024px) {
  .hw-specs { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .quad-grid, .two-col { grid-template-columns: 1fr; }
}
</style>
