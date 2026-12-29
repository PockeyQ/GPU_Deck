<template>
  <div class="procs-page">
    <!-- Top Visual Analytics: Member VRAM Bar + Member Storage Donut -->
    <section class="charts-pair">
      <article class="panel chart-card">
        <div class="cc-head">
          <span class="panel-title">
            <Icon name="gpu" :size="16" />
            <span>成员显存占用对比</span>
            <span class="pill pill-muted num">{{ activeVramUserCount }} 人在用</span>
          </span>
          <div class="head-tools">
            <button v-if="selectedUser" class="clear-chip" @click="selectedUser = ''">
              筛选：{{ selectedUser }} ×
            </button>
            <el-button size="small" :loading="loading" @click="load">刷新</el-button>
          </div>
        </div>
        <EChartBox
          :option="vramBarOption"
          :height="230"
          :empty="!vramUsers.length"
          empty-text="当前无活跃显存占用"
          @chart-click="onUserBarClick"
        />
      </article>

      <article class="panel chart-card">
        <div class="cc-head">
          <span class="panel-title">
            <Icon name="disk" :size="16" />
            <span>成员目录存储分布</span>
            <span class="pill pill-muted num">{{ storageUserCount }} 个目录</span>
          </span>
          <span class="muted small">点击色块筛选成员</span>
        </div>
        <EChartBox
          :option="storagePieOption"
          :height="230"
          :empty="!storageUsers.length"
          empty-text="暂无目录存储扫描数据"
          @chart-click="onUserPieClick"
        />
      </article>
    </section>

    <!-- All-Cluster GPU Process Table -->
    <section class="panel">
      <div class="panel-head">
        <span class="panel-title">
          <Icon name="activity" :size="16" />
          <span>全集群 GPU 进程清单</span>
          <span class="pill pill-primary num">{{ filteredProcs.length }} 个</span>
        </span>
        <div class="head-tools">
          <el-select v-model="hostFilter" size="small" clearable placeholder="全部节点" style="width: 126px">
            <el-option v-for="h in hostNames" :key="h" :label="h" :value="h" />
          </el-select>
          <el-input
            v-model="search"
            size="small"
            clearable
            placeholder="搜用户 / PID / 命令…"
            style="width: 210px"
          >
            <template #prefix><Icon name="search" :size="14" /></template>
          </el-input>
          <el-checkbox v-model="onlyMine" size="small" border>只看我的</el-checkbox>
        </div>
      </div>

      <div class="panel-body table-wrap">
        <el-table :data="filteredProcs" v-loading="loading" size="small" empty-text="当前没有符合条件的 GPU 进程">
          <el-table-column label="节点" width="76" sortable prop="host_name">
            <template #default="{ row }">
              <el-link type="primary" :underline="false" @click="$router.push(`/host/${row.host_id}`)">
                <b class="mono">{{ row.host_name }}</b>
              </el-link>
            </template>
          </el-table-column>

          <el-table-column label="显卡" width="138">
            <template #default="{ row }">
              <div class="gpu-col">
                <span class="pill pill-muted mono">GPU {{ row.gpu_index ?? '-' }}</span>
                <span class="muted small">{{ shortGpuName(row.gpu_name) }}</span>
              </div>
            </template>
          </el-table-column>

          <el-table-column prop="pid" label="PID" width="76" sortable>
            <template #default="{ row }"><span class="mono">{{ row.pid }}</span></template>
          </el-table-column>

          <el-table-column label="用户" width="112" sortable prop="user">
            <template #default="{ row }">
              <span class="user-cell">
                <span>{{ row.user || '-' }}</span>
                <span v-if="row.is_mine" class="pill pill-primary">我</span>
              </span>
            </template>
          </el-table-column>

          <el-table-column label="显存占用" width="122" sortable prop="mem">
            <template #default="{ row }">
              <div class="vram-col num">
                <b>{{ fmtBytes(row.mem) }}</b>
                <span v-if="row.gpu_mem_total" class="muted">
                  ({{ Math.round((100 * (row.mem || 0)) / row.gpu_mem_total) }}%)
                </span>
              </div>
            </template>
          </el-table-column>

          <el-table-column label="RSS" width="80" sortable prop="rss">
            <template #default="{ row }"><span class="num muted">{{ fmtBytes(row.rss) }}</span></template>
          </el-table-column>

          <el-table-column label="已运行" width="96" sortable prop="etime">
            <template #default="{ row }"><span class="num">{{ fmtDuration(row.etime) }}</span></template>
          </el-table-column>

          <el-table-column label="工作目录 / 命令" min-width="240">
            <template #default="{ row }">
              <div class="cmd-cell">
                <div class="cmd-top-row">
                  <div class="cmd-text mono" :title="row.cmd || ''">
                    {{ row.cmd || (row.hidden ? '(隐藏或已退出)' : '-') }}
                  </div>
                  <span v-if="isSuspectStuck(row)" class="pill pill-load" title="显存占用 >2G 且运行超过 30 分钟，但对应卡算力极低">
                    疑似挂起
                  </span>
                </div>
                <button
                  v-if="row.cwd && row.is_mine"
                  class="cwd-link mono"
                  title="点击在文件管理中打开该工作目录（便于追踪日志）"
                  @click="openCwd(row)"
                >
                  📁 {{ row.cwd }} →
                </button>
                <div v-else-if="row.cwd" class="cwd-text mono" :title="row.cwd">
                  cwd: {{ row.cwd }}
                </div>
              </div>
            </template>
          </el-table-column>

          <el-table-column label="操作" width="170" fixed="right">
            <template #default="{ row }">
              <div class="row-ops">
                <el-button
                  v-if="row.cmd"
                  link
                  size="small"
                  type="primary"
                  @click="copyCmd(row.cmd)"
                >
                  复制命令
                </el-button>
                <el-button
                  link
                  size="small"
                  @click="$router.push(`/host/${row.host_id}/terminal`)"
                >
                  终端
                </el-button>
                <el-dropdown
                  v-if="row.is_mine"
                  trigger="click"
                  @command="(sig) => killProc(row, sig)"
                >
                  <el-button link size="small" type="danger" :loading="killing === `${row.host_id}-${row.pid}`">
                    终止 ▾
                  </el-button>
                  <template #dropdown>
                    <el-dropdown-menu>
                      <el-dropdown-item command="TERM">发送 SIGTERM（温和停止）</el-dropdown-item>
                      <el-dropdown-item command="KILL" divided>发送 SIGKILL（强制杀死 -9）</el-dropdown-item>
                    </el-dropdown-menu>
                  </template>
                </el-dropdown>
              </div>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { get, post } from '../api'
import { copyText, fmtBytes, fmtDuration, shortGpuName } from '../format'
import { refreshHosts, store } from '../store'
import EChartBox from '../components/EChartBox.vue'
import Icon from '../components/Icon.vue'

const PIE_COLORS = ['#0EA5E9', '#10B981', '#8B5CF6', '#F59E0B', '#F43F5E', '#14B8A6', '#EC4899', '#6366F1']
const router = useRouter()

function isSuspectStuck(row) {
  if ((row.mem || 0) < 2 * 1024 ** 3 || (row.etime || 0) < 1800) return false
  const h = store.hosts.find((x) => x.id === row.host_id)
  const g = (h?.snapshot?.gpus || []).find((x) => x.index === row.gpu_index)
  return g && g.util != null && g.util < 2
}

function openCwd(row) {
  const m = String(row.cwd || '').match(/^\/(?:home|mnt\/[^/]+)\/[^/]+\/?(.*)$/)
  const rel = m ? m[1] : ''
  router.push({ path: `/host/${row.host_id}/files`, query: rel ? { path: rel } : {} })
}

const loading = ref(false)
const processes = ref([])
const leaderboard = ref([])
const onlyMine = ref(false)
const hostFilter = ref('')
const selectedUser = ref('')
const search = ref('')
const killing = ref('')
let timer = null

const hostNames = computed(() =>
  [...new Set(processes.value.map((p) => p.host_name))].sort()
)

const activeVramUserCount = computed(() =>
  leaderboard.value.filter((u) => (u.vram_bytes || 0) > 0).length
)

const storageUserCount = computed(() =>
  leaderboard.value.filter((u) => (u.storage_bytes || 0) > 0).length
)

const vramUsers = computed(() =>
  leaderboard.value.filter((u) => (u.vram_bytes || 0) > 0).slice(0, 10)
)

const storageUsers = computed(() =>
  leaderboard.value
    .filter((u) => (u.storage_bytes || 0) > 0)
    .slice()
    .sort((a, b) => b.storage_bytes - a.storage_bytes)
    .slice(0, 8)
)

const vramBarOption = computed(() => {
  const dark = store.theme === 'dark'
  const textSub = dark ? '#8A9BB5' : '#64748B'
  const gridLine = dark ? 'rgba(52,74,112,0.4)' : 'rgba(203,213,225,0.6)'
  const items = vramUsers.value.slice().reverse()
  return {
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      backgroundColor: dark ? '#1A2840' : '#FFFFFF',
      borderColor: dark ? '#344A70' : '#DCE8F3',
      textStyle: { color: dark ? '#E8EEF7' : '#1E293B', fontSize: 12 },
      formatter: (arr) => {
        const p = arr[0]
        const u = items[p.dataIndex]
        return `<b>${u.user}</b><br/>显存：${fmtBytes(u.vram_bytes)}<br/>占卡：${u.gpu_count} 卡 · ${u.proc_count} 进程`
      },
    },
    grid: { left: 82, right: 56, top: 10, bottom: 22 },
    xAxis: {
      type: 'value',
      axisLabel: { color: textSub, fontSize: 11, formatter: (v) => v + 'G' },
      splitLine: { lineStyle: { color: gridLine, type: 'dashed' } },
    },
    yAxis: {
      type: 'category',
      data: items.map((u) => u.user),
      axisLine: { lineStyle: { color: gridLine } },
      axisTick: { show: false },
      axisLabel: { color: dark ? '#E8EEF7' : '#1E293B', fontSize: 12, fontWeight: 600 },
    },
    series: [
      {
        type: 'bar',
        barMaxWidth: 18,
        data: items.map((u) => ({
          value: Number(((u.vram_bytes || 0) / (1024 ** 3)).toFixed(1)),
          itemStyle: {
            borderRadius: [0, 8, 8, 0],
            color: u.user === selectedUser.value
              ? '#F59E0B'
              : u.is_mine
                ? '#0EA5E9'
                : '#10B981',
          },
        })),
        label: {
          show: true,
          position: 'right',
          color: textSub,
          fontSize: 11,
          formatter: '{c}G',
        },
      },
    ],
  }
})

const storagePieOption = computed(() => {
  const dark = store.theme === 'dark'
  const textSub = dark ? '#8A9BB5' : '#64748B'
  const totalBytes = storageUsers.value.reduce((s, u) => s + (u.storage_bytes || 0), 0)
  return {
    tooltip: {
      trigger: 'item',
      backgroundColor: dark ? '#1A2840' : '#FFFFFF',
      borderColor: dark ? '#344A70' : '#DCE8F3',
      textStyle: { color: dark ? '#E8EEF7' : '#1E293B', fontSize: 12 },
      formatter: (p) => `<b>${p.name}</b><br/>目录占用：${fmtBytes(p.data.rawBytes)} (${p.percent}%)`,
    },
    legend: {
      right: 6,
      top: 'middle',
      orient: 'vertical',
      icon: 'circle',
      itemWidth: 8,
      itemHeight: 8,
      textStyle: { color: textSub, fontSize: 11.5 },
    },
    title: {
      text: fmtBytes(totalBytes),
      subtext: '总扫描存储',
      left: '34%',
      top: '41%',
      textAlign: 'center',
      textStyle: { fontSize: 15, fontWeight: 700, color: dark ? '#E8EEF7' : '#1E293B' },
      subtextStyle: { fontSize: 11, color: textSub },
    },
    series: [
      {
        type: 'pie',
        radius: ['52%', '78%'],
        center: ['35%', '50%'],
        itemStyle: {
          borderRadius: 6,
          borderColor: dark ? '#162235' : '#FFFFFF',
          borderWidth: 2,
        },
        label: { show: false },
        data: storageUsers.value.map((u, idx) => ({
          name: u.user,
          value: Number(((u.storage_bytes || 0) / (1024 ** 3)).toFixed(1)),
          rawBytes: u.storage_bytes,
          itemStyle: { color: PIE_COLORS[idx % PIE_COLORS.length] },
        })),
      },
    ],
  }
})

function onUserBarClick(params) {
  selectedUser.value = selectedUser.value === params.name ? '' : params.name
}

function onUserPieClick(params) {
  selectedUser.value = selectedUser.value === params.name ? '' : params.name
}

const filteredProcs = computed(() => {
  const q = search.value.trim().toLowerCase()
  return processes.value.filter((p) => {
    if (onlyMine.value && !p.is_mine) return false
    if (hostFilter.value && p.host_name !== hostFilter.value) return false
    if (selectedUser.value && (p.user || 'unknown') !== selectedUser.value) return false
    if (q) {
      const hay = [p.host_name, p.user, p.pid, p.cmd, p.cwd, p.gpu_name]
        .filter((x) => x !== null && x !== undefined)
        .join(' ')
        .toLowerCase()
      if (!hay.includes(q)) return false
    }
    return true
  })
})

async function load() {
  loading.value = true
  try {
    const r = await get('/api/hosts/processes')
    processes.value = r.processes || []
    leaderboard.value = r.leaderboard || []
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loading.value = false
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
  const sigLabel = signal === 'KILL' ? 'SIGKILL (-9 强制终止)' : 'SIGTERM (温和终止)'
  try {
    await ElMessageBox.confirm(
      `确认向 ${row.host_name} 上的进程 PID ${row.pid} 发送 ${sigLabel}？将通过你本人的 SSH 凭据执行。`,
      '终止我的 GPU 进程',
      {
        type: 'warning',
        confirmButtonText: signal === 'KILL' ? '强制杀死' : '发送停止信号',
        confirmButtonClass: 'el-button--danger',
      }
    )
    killing.value = `${row.host_id}-${row.pid}`
    await post(`/api/hosts/${row.host_id}/processes/${row.pid}/kill`, { signal })
    ElMessage.success(`已向 PID ${row.pid} 发送 ${signal}`)
    setTimeout(() => {
      load()
      refreshHosts(true).catch(() => {})
    }, 1500)
  } catch (e) {
    if (e !== 'cancel' && e !== 'close' && e?.message) ElMessage.error(e.message)
  } finally {
    killing.value = ''
  }
}

onMounted(() => {
  load()
  timer = setInterval(load, 20000)
})

onBeforeUnmount(() => clearInterval(timer))
</script>

<style scoped>
.procs-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.charts-pair {
  display: grid;
  grid-template-columns: 1.25fr 1fr;
  gap: 16px;
}

.chart-card {
  padding: 14px 18px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.cc-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.head-tools {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.clear-chip {
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid var(--border-accent);
  background: var(--accent-primary-soft);
  color: var(--accent-primary);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.table-wrap { padding: 0 0 8px; }
.gpu-col { display: flex; align-items: center; gap: 6px; }
.small { font-size: 11.5px; }
.muted { color: var(--text-muted); }
.user-cell { display: inline-flex; align-items: center; gap: 6px; }

.cmd-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.cmd-text {
  font-size: 12px;
  color: var(--text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 440px;
}

.cwd-text {
  font-size: 11px;
  color: var(--text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 440px;
}

.cmd-top-row { display: flex; align-items: center; gap: 6px; }
.cwd-link {
  border: none;
  background: transparent;
  padding: 0;
  text-align: left;
  font-size: 11px;
  color: var(--accent-primary);
  cursor: pointer;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 440px;
}
.cwd-link:hover { text-decoration: underline; }

.row-ops { display: flex; align-items: center; gap: 8px; }

@media (max-width: 960px) {
  .charts-pair { grid-template-columns: 1fr; }
}
</style>
