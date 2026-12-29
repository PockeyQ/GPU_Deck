<template>
  <div class="health-page">
    <!-- Top Visual Health Overview -->
    <section class="health-hero">
      <article class="panel score-card">
        <GaugeRing
          :value="report.avg_score"
          :size="112"
          :stroke="9"
          :color="scoreColor(report.avg_score)"
          :text="`${Math.round(report.avg_score)}`"
          label="集群健康分"
        />
        <div class="sc-meta">
          <div class="sc-title">全集群硬件体检</div>
          <div class="sc-sub">覆盖 GPU（掉卡/PCIe/ECC/Xid）、内存（EDAC/OOM）、CPU（温度/MCE）、硬盘（SMART/只读/满盘）</div>
          <div class="sc-btns">
            <el-button size="small" :loading="loading" @click="load">刷新报告</el-button>
            <el-button v-if="isAdmin" size="small" type="primary" :loading="triggering" @click="triggerAll">
              全量采集体检
            </el-button>
          </div>
        </div>
      </article>

      <article class="panel chart-card">
        <div class="cc-title">各节点健康评分对比</div>
        <EChartBox :option="scoreBarOption" :height="170" :empty="!report.hosts.length" />
      </article>
    </section>

    <!-- Per-Host 4-Pillar Health Cards -->
    <div class="hosts-list">
      <section v-for="h in report.hosts" :key="h.host_id" class="panel h-card">
        <header class="hc-head">
          <div class="hc-left">
            <GaugeRing :value="h.score" :size="48" :stroke="5" :color="scoreColor(h.score)" :text="String(h.score)" />
            <div>
              <div class="hc-name-row">
                <span class="beacon" :class="h.status" />
                <b>{{ h.name }}</b>
                <span class="mono muted small">{{ h.ip }}</span>
                <span v-if="h.driver" class="pill pill-muted mono">Driver {{ h.driver }}</span>
                <span v-if="h.expected_gpu_count" class="pill mono" :class="h.gpu_count < h.expected_gpu_count ? 'pill-hot' : 'pill-idle'">
                  GPU {{ h.gpu_count }}/{{ h.expected_gpu_count }}
                </span>
              </div>
              <div class="muted tiny num">
                最近体检：{{ fmtRel(h.last_seen_at) }} · SMART 扫描：{{ h.storage_ts ? fmtRel(h.storage_ts) : '待扫描' }}
              </div>
            </div>
          </div>

          <div class="hc-right">
            <el-button size="small" plain @click="toggleExpand(h.host_id)">
              {{ expanded[h.host_id] ? '收起明细' : '展开硬件明细' }}
            </el-button>
            <el-button size="small" @click="$router.push(`/host/${h.host_id}`)">节点详情</el-button>
          </div>
        </header>

        <!-- 4 Pillars -->
        <div class="pillars-grid">
          <div v-for="(p, key) in h.pillars" :key="key" class="pillar" :class="`st-${p.status}`">
            <div class="p-top">
              <span class="p-name">{{ PILLAR_LABEL[key] }}</span>
              <span class="pill" :class="p.status === 'ok' ? 'pill-idle' : p.status === 'danger' ? 'pill-hot' : 'pill-load'">
                {{ p.status === 'ok' ? '正常' : p.status === 'danger' ? '告警' : '注意' }}
              </span>
            </div>
            <div class="p-sum num">{{ p.summary }}</div>
            <ul v-if="p.details?.length" class="p-list">
              <li v-for="(d, i) in p.details" :key="i">{{ d }}</li>
            </ul>
          </div>
        </div>

        <!-- Expandable Deep Hardware Details -->
        <div v-if="expanded[h.host_id]" class="deep-box">
          <div v-if="h.gpus_diag?.length" class="deep-sec">
            <div class="ds-title">GPU PCIe / ECC / 限频明细</div>
            <el-table :data="h.gpus_diag" size="small">
              <el-table-column label="GPU" width="76">
                <template #default="{ row }"><span class="mono">GPU {{ row.index }}</span></template>
              </el-table-column>
              <el-table-column prop="name" label="型号" min-width="170" />
              <el-table-column label="温度" width="75">
                <template #default="{ row }"><span class="num">{{ row.temp != null ? Math.round(row.temp) + '°C' : '-' }}</span></template>
              </el-table-column>
              <el-table-column label="PCIe 链路" width="145">
                <template #default="{ row }">
                  <span class="mono" :style="{ color: row.pcie_width && row.pcie_width_max && row.pcie_width < row.pcie_width_max ? 'var(--accent-load)' : '' }">
                    Gen{{ row.pcie_gen ?? '?' }} x{{ row.pcie_width ?? '?' }} / max Gen{{ row.pcie_gen_max ?? '?' }} x{{ row.pcie_width_max ?? '?' }}
                  </span>
                </template>
              </el-table-column>
              <el-table-column label="P-State" width="80">
                <template #default="{ row }"><span class="mono">{{ row.pstate || '-' }}</span></template>
              </el-table-column>
              <el-table-column label="ECC 不可纠错" width="110">
                <template #default="{ row }">
                  <span class="num" :style="{ color: (row.ecc_uncorrected || 0) > 0 ? 'var(--accent-hot)' : '' }">
                    {{ row.ecc_uncorrected ?? 'N/A' }}
                  </span>
                </template>
              </el-table-column>
              <el-table-column label="限频状态" min-width="140">
                <template #default="{ row }">
                  <span class="mono small">{{ row.throttle || '无' }}</span>
                </template>
              </el-table-column>
            </el-table>
          </div>

          <div v-if="h.smart?.length" class="deep-sec">
            <div class="ds-title">硬盘 SMART 体检（{{ h.smart.length }} 块）</div>
            <el-table :data="h.smart" size="small">
              <el-table-column prop="dev" label="设备" width="130">
                <template #default="{ row }"><span class="mono">{{ row.dev }}</span></template>
              </el-table-column>
              <el-table-column prop="model" label="型号" min-width="180" />
              <el-table-column label="SMART 状态" width="105">
                <template #default="{ row }">
                  <span class="pill" :class="row.passed === false ? 'pill-hot' : 'pill-idle'">
                    {{ row.passed === false ? '失败' : '通过' }}
                  </span>
                </template>
              </el-table-column>
              <el-table-column label="温度" width="75">
                <template #default="{ row }"><span class="num">{{ row.temp != null ? row.temp + '°C' : '-' }}</span></template>
              </el-table-column>
              <el-table-column label="NVMe 磨损" width="95">
                <template #default="{ row }"><span class="num">{{ row.wear_pct != null ? row.wear_pct + '%' : '-' }}</span></template>
              </el-table-column>
              <el-table-column label="坏道/介质错" width="110">
                <template #default="{ row }"><span class="num">{{ row.media_errors ?? row.reallocated_sectors ?? 0 }}</span></template>
              </el-table-column>
            </el-table>
          </div>

          <div
            v-if="h.raw_health?.xid_errors?.length || h.raw_health?.mce_errors?.length || h.raw_health?.disk_io_errors?.length"
            class="deep-sec"
          >
            <div class="ds-title">内核硬件错误日志摘要（dmesg）</div>
            <pre class="log-pre mono">{{ [...(h.raw_health.xid_errors || []), ...(h.raw_health.mce_errors || []), ...(h.raw_health.disk_io_errors || [])].join('\n') }}</pre>
          </div>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { get, post } from '../api'
import { fmtRel } from '../format'
import { store } from '../store'
import EChartBox from '../components/EChartBox.vue'
import GaugeRing from '../components/GaugeRing.vue'

const PILLAR_LABEL = { gpu: 'GPU 显卡', mem: '系统内存', cpu: '处理器 CPU', disk: '本地硬盘' }
const isAdmin = computed(() => !!store.user?.is_admin)

const loading = ref(false)
const triggering = ref(false)
const report = ref({ avg_score: 100, hosts: [] })
const expanded = reactive({})

function scoreColor(s) {
  if (s >= 85) return 'var(--accent-idle)'
  if (s >= 65) return 'var(--accent-load)'
  return 'var(--accent-hot)'
}

function toggleExpand(hid) {
  expanded[hid] = !expanded[hid]
}

const scoreBarOption = computed(() => {
  const dark = store.theme === 'dark'
  const textSub = dark ? '#8A9BB5' : '#64748B'
  const gridLine = dark ? 'rgba(52,74,112,0.4)' : 'rgba(203,213,225,0.6)'
  return {
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    grid: { left: 36, right: 16, top: 14, bottom: 24 },
    xAxis: { type: 'category', data: report.value.hosts.map((h) => h.name), axisLabel: { color: textSub, fontWeight: 600 } },
    yAxis: { type: 'value', max: 100, axisLabel: { color: textSub, fontSize: 11 }, splitLine: { lineStyle: { color: gridLine, type: 'dashed' } } },
    series: [{
      name: '健康分',
      type: 'bar',
      barMaxWidth: 28,
      data: report.value.hosts.map((h) => ({
        value: h.score,
        itemStyle: {
          borderRadius: [7, 7, 0, 0],
          color: h.score >= 85 ? '#10B981' : h.score >= 65 ? '#F59E0B' : '#F43F5E',
        },
      })),
    }],
  }
})

async function load() {
  loading.value = true
  try {
    report.value = await get('/api/hosts/health-report')
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loading.value = false
  }
}

async function triggerAll() {
  triggering.value = true
  try {
    await post('/api/admin/collect-all', null, { mode: 'fast' })
    ElMessage.success('全集群硬件体检采集完成')
    load()
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    triggering.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.health-page { display: flex; flex-direction: column; gap: 16px; }
.health-hero { display: grid; grid-template-columns: 1fr 1.15fr; gap: 16px; }
.score-card { padding: 18px 22px; display: flex; align-items: center; gap: 20px; }
.sc-title { font-size: 18px; font-weight: 700; margin-bottom: 4px; }
.sc-sub { font-size: 12.5px; color: var(--text-muted); line-height: 1.55; margin-bottom: 12px; }
.sc-btns { display: flex; gap: 8px; }
.chart-card { padding: 14px 18px; }
.cc-title { font-size: 13.5px; font-weight: 700; margin-bottom: 4px; }

.hosts-list { display: flex; flex-direction: column; gap: 14px; }
.h-card { overflow: hidden; }
.hc-head {
  padding: 13px 18px;
  border-bottom: 1px solid var(--border-subtle);
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.hc-left { display: flex; align-items: center; gap: 12px; }
.hc-name-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.hc-right { display: flex; gap: 8px; }

.pillars-grid {
  padding: 14px 18px;
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

.pillar {
  padding: 11px 13px;
  border-radius: 11px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
}
.pillar.st-warning { border-color: rgba(245, 158, 11, 0.45); background: var(--accent-load-soft); }
.pillar.st-danger { border-color: rgba(244, 63, 94, 0.45); background: var(--accent-hot-soft); }

.p-top { display: flex; justify-content: space-between; align-items: center; margin-bottom: 5px; }
.p-name { font-size: 12.5px; font-weight: 700; }
.p-sum { font-size: 12px; color: var(--text-secondary); }
.p-list { margin: 6px 0 0; padding-left: 16px; font-size: 11.5px; color: var(--text-primary); }

.deep-box {
  padding: 0 18px 16px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.ds-title { font-size: 12.5px; font-weight: 700; margin-bottom: 6px; color: var(--text-secondary); }
.log-pre {
  margin: 0;
  padding: 10px 12px;
  border-radius: 9px;
  background: var(--bg-inset);
  font-size: 11.5px;
  max-height: 200px;
  overflow: auto;
}

.small { font-size: 11.5px; }
.tiny { font-size: 11px; }
.muted { color: var(--text-muted); }

@media (max-width: 1024px) {
  .health-hero, .pillars-grid { grid-template-columns: 1fr 1fr; }
}
@media (max-width: 680px) {
  .health-hero, .pillars-grid { grid-template-columns: 1fr; }
}
</style>
