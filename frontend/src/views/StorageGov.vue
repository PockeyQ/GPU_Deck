<template>
  <div class="stor-page">
    <!-- Top 2 Visual Charts -->
    <section class="charts-pair">
      <article class="panel card">
        <div class="c-head">
          <span class="panel-title"><Icon name="disk" :size="16" /> 各节点本地磁盘水位</span>
          <el-button size="small" :loading="loading" @click="load">刷新</el-button>
        </div>
        <EChartBox :option="diskBarOption" :height="235" :empty="!flatDisks.length" />
      </article>

      <article class="panel card">
        <div class="c-head">
          <span class="panel-title"><Icon name="users" :size="16" /> 成员跨机存储占用分布</span>
          <span class="muted small">每 6 小时低优先级扫描</span>
        </div>
        <EChartBox :option="userPieOption" :height="235" :empty="!data.users_rank.length" />
      </article>
    </section>

    <!-- Large Directories & Cache Governance Table -->
    <section class="panel">
      <div class="panel-head">
        <span class="panel-title">
          <Icon name="folder" :size="16" />
          <span>{{ onlyMine || !isAdmin ? '我的大目录与缓存清理定位' : '全集群 Top 大目录治理清单' }}</span>
          <span class="pill pill-primary num">{{ visibleDirs.length }} 项</span>
        </span>
        <div class="tools">
          <el-select v-model="catFilter" size="small" clearable placeholder="全部类型" style="width: 150px">
            <el-option v-for="(m, k) in CACHE_CATEGORY_META" :key="k" :label="m.label" :value="k" />
          </el-select>
          <el-checkbox v-if="isAdmin" v-model="onlyMine" size="small" border>仅看我的</el-checkbox>
          <el-button v-if="isAdmin" size="small" type="primary" plain :loading="scanning" @click="scanAll">全量扫描存储</el-button>
        </div>
      </div>

      <div class="panel-body table-pad">
        <el-table :data="visibleDirs" v-loading="loading" size="small" empty-text="暂无子目录明细（等待 6 小时周期或由管理员点「全量扫描存储」触发）">
          <el-table-column prop="host_name" label="节点" width="80">
            <template #default="{ row }"><b class="mono">{{ row.host_name }}</b></template>
          </el-table-column>
          <el-table-column label="用户" width="115">
            <template #default="{ row }">
              <span>{{ row.user }}</span>
              <span v-if="row.is_mine" class="pill pill-primary" style="margin-left: 4px">我</span>
            </template>
          </el-table-column>
          <el-table-column label="类型识别" width="140">
            <template #default="{ row }">
              <el-tag :type="CACHE_CATEGORY_META[row.category]?.color || 'info'" size="small" effect="plain">
                {{ CACHE_CATEGORY_META[row.category]?.label || row.category }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="子目录路径" min-width="280" show-overflow-tooltip>
            <template #default="{ row }"><span class="mono">{{ row.full_path || `~/${row.rel}` }}</span></template>
          </el-table-column>
          <el-table-column label="体积" width="120" sortable prop="bytes">
            <template #default="{ row }"><b class="num">{{ fmtBytes(row.bytes) }}</b></template>
          </el-table-column>
          <el-table-column label="安全操作" width="150" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="row.is_mine"
                link
                type="primary"
                size="small"
                @click="openInFiles(row)"
              >
                去文件管理清理 →
              </el-button>
              <span v-else class="muted small">仅本人可清理</span>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { get, post } from '../api'
import { CACHE_CATEGORY_META, fmtBytes } from '../format'
import { store } from '../store'
import EChartBox from '../components/EChartBox.vue'
import Icon from '../components/Icon.vue'

const PIE_COLORS = ['#0EA5E9', '#10B981', '#8B5CF6', '#F59E0B', '#F43F5E', '#14B8A6', '#EC4899']
const router = useRouter()
const isAdmin = computed(() => !!store.user?.is_admin)

const loading = ref(false)
const scanning = ref(false)
const onlyMine = ref(false)
const catFilter = ref('')
const data = ref({ host_disks: [], users_rank: [], my_large_dirs: [], top_dirs: [] })

const flatDisks = computed(() => {
  const arr = []
  for (const h of data.value.host_disks || []) {
    for (const d of h.disks || []) {
      arr.push({ label: `${h.host_name} ${d.mount}`, pct: Math.round(d.pct || 0), used: d.used, total: d.total })
    }
  }
  return arr.sort((a, b) => a.pct - b.pct)
})

const diskBarOption = computed(() => {
  const dark = store.theme === 'dark'
  const textSub = dark ? '#8A9BB5' : '#64748B'
  const gridLine = dark ? 'rgba(52,74,112,0.4)' : 'rgba(203,213,225,0.6)'
  return {
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      formatter: (arr) => {
        const d = flatDisks.value[arr[0].dataIndex]
        return `<b>${d.label}</b><br/>使用率：${d.pct}%（${fmtBytes(d.used)} / ${fmtBytes(d.total)}）`
      },
    },
    grid: { left: 118, right: 42, top: 8, bottom: 22 },
    xAxis: { type: 'value', max: 100, axisLabel: { color: textSub, fontSize: 11, formatter: '{value}%' }, splitLine: { lineStyle: { color: gridLine, type: 'dashed' } } },
    yAxis: { type: 'category', data: flatDisks.value.map((d) => d.label), axisLabel: { color: dark ? '#E8EEF7' : '#1E293B', fontSize: 11.5 }, axisTick: { show: false } },
    series: [{
      type: 'bar',
      barMaxWidth: 16,
      label: { show: true, position: 'right', color: textSub, fontSize: 11, formatter: '{c}%' },
      data: flatDisks.value.map((d) => ({
        value: d.pct,
        itemStyle: {
          borderRadius: [0, 6, 6, 0],
          color: d.pct >= 90 ? '#F43F5E' : d.pct >= 80 ? '#F59E0B' : '#10B981',
        },
      })),
    }],
  }
})

const userPieOption = computed(() => {
  const dark = store.theme === 'dark'
  const textSub = dark ? '#8A9BB5' : '#64748B'
  const items = (data.value.users_rank || []).slice(0, 8)
  const total = items.reduce((s, u) => s + (u.total_bytes || 0), 0)
  return {
    tooltip: {
      trigger: 'item',
      formatter: (p) => `<b>${p.name}</b>：${fmtBytes(p.data.rawBytes)} (${p.percent}%)`,
    },
    legend: { right: 8, top: 'middle', orient: 'vertical', icon: 'circle', itemWidth: 8, itemHeight: 8, textStyle: { color: textSub, fontSize: 11.5 } },
    title: {
      text: fmtBytes(total),
      subtext: '总扫描占用',
      left: '34%',
      top: '40%',
      textAlign: 'center',
      textStyle: { fontSize: 15, fontWeight: 700, color: dark ? '#E8EEF7' : '#1E293B' },
      subtextStyle: { fontSize: 11, color: textSub },
    },
    series: [{
      type: 'pie',
      radius: ['52%', '78%'],
      center: ['35%', '50%'],
      itemStyle: { borderRadius: 6, borderColor: dark ? '#162235' : '#FFFFFF', borderWidth: 2 },
      label: { show: false },
      data: items.map((u, idx) => ({
        name: u.user,
        value: Number((u.total_bytes / (1024 ** 3)).toFixed(1)),
        rawBytes: u.total_bytes,
        itemStyle: { color: PIE_COLORS[idx % PIE_COLORS.length] },
      })),
    }],
  }
})

const visibleDirs = computed(() => {
  const src = onlyMine.value || !isAdmin.value ? data.value.my_large_dirs : data.value.top_dirs
  return (src || []).filter((d) => !catFilter.value || d.category === catFilter.value)
})

function openInFiles(row) {
  router.push({ path: `/host/${row.host_id}/files`, query: { path: row.full_path || row.rel } })
}

async function load() {
  loading.value = true
  try {
    data.value = await get('/api/hosts/storage-overview')
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loading.value = false
  }
}

async function scanAll() {
  scanning.value = true
  try {
    await post('/api/admin/collect-all', null, { mode: 'storage' })
    ElMessage.success('全量存储扫描已完成')
    load()
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    scanning.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.stor-page { display: flex; flex-direction: column; gap: 16px; }
.charts-pair { display: grid; grid-template-columns: 1.15fr 1fr; gap: 16px; }
.card { padding: 14px 18px; display: flex; flex-direction: column; gap: 8px; }
.c-head { display: flex; justify-content: space-between; align-items: center; }
.tools { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.table-pad { padding: 0 0 8px; }
.small { font-size: 11.5px; }
.muted { color: var(--text-muted); }

@media (max-width: 960px) {
  .charts-pair { grid-template-columns: 1fr; }
}
</style>
