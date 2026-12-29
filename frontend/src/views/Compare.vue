<template>
  <div class="cmp-page">
    <!-- Saved Views & GPU Picker -->
    <section class="panel picker-panel">
      <div class="panel-head">
        <span class="panel-title">
          <Icon name="compare" :size="16" />
          <span>自定义跨节点 GPU 对比看板</span>
          <span class="pill pill-primary num">已选 {{ selected.length }} 张卡</span>
        </span>
        <div class="tools">
          <el-select v-model="metric" size="small" style="width: 150px" @change="loadSeries">
            <el-option label="GPU 利用率 (%)" value="gpu_util" />
            <el-option label="GPU 显存占用" value="gpu_mem" />
            <el-option label="GPU 温度 (°C)" value="gpu_temp" />
            <el-option label="GPU 功耗 (W)" value="gpu_power" />
          </el-select>
          <el-radio-group v-model="range" size="small" @change="loadSeries">
            <el-radio-button v-for="r in ['1h', '6h', '24h', '7d', '30d']" :key="r" :value="r">{{ r }}</el-radio-button>
          </el-radio-group>
          <el-button size="small" type="primary" :disabled="!selected.length" @click="saveCurrent">保存方案</el-button>
          <el-button size="small" :disabled="!selected.length" @click="clearAll">清空</el-button>
        </div>
      </div>

      <div class="panel-body">
        <!-- Saved Views Pills -->
        <div v-if="views.length" class="saved-row">
          <span class="muted small">我的方案：</span>
          <span v-for="v in views" :key="v.id" class="view-chip">
            <button class="vc-name" @click="applyView(v)">{{ v.name }} ({{ v.items.length }}卡)</button>
            <button class="vc-del" @click="removeView(v)">×</button>
          </span>
        </div>

        <!-- Cross-Host GPU Selector Matrix -->
        <div class="picker-hosts">
          <div v-for="h in store.hosts" :key="h.id" class="ph-group">
            <div class="ph-head">
              <span class="beacon" :class="h.status" />
              <b>{{ h.name }}</b>
            </div>
            <div class="ph-chips">
              <button
                v-for="g in h.snapshot?.gpus || []"
                :key="`${h.id}:${g.index}`"
                class="g-chip"
                :class="{ active: isSelected(h.id, g.index) }"
                @click="toggle(h.id, g.index)"
              >
                <span class="mono">GPU {{ g.index }}</span>
                <span class="muted tiny">{{ shortGpuName(g.name) }}</span>
              </button>
              <span v-if="!(h.snapshot?.gpus || []).length" class="muted tiny">无卡数据</span>
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- Comparison Chart -->
    <section class="panel">
      <div class="panel-head">
        <span class="panel-title">跨机实时对比曲线</span>
        <span class="muted small">勾选上方任意多台机器的显卡，同屏对比训练波动与温度功耗</span>
      </div>
      <div class="panel-body">
        <LineChart :series="seriesData.series" :unit="seriesData.unit" :height="380" :zoom="true" />
      </div>
    </section>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { del, get, post } from '../api'
import { shortGpuName } from '../format'
import { store } from '../store'
import Icon from '../components/Icon.vue'
import LineChart from '../components/LineChart.vue'

const views = ref([])
const selected = ref([])
const metric = ref('gpu_util')
const range = ref('6h')
const seriesData = ref({ series: [], unit: '%' })

function isSelected(hid, gidx) {
  return selected.value.some((x) => x.host_id === hid && x.gpu_index === gidx)
}

function toggle(hid, gidx) {
  const idx = selected.value.findIndex((x) => x.host_id === hid && x.gpu_index === gidx)
  if (idx >= 0) selected.value.splice(idx, 1)
  else if (selected.value.length < 16) selected.value.push({ host_id: hid, gpu_index: gidx })
  else ElMessage.warning('最多同时对比 16 张显卡')
  loadSeries()
}

function clearAll() {
  selected.value = []
  seriesData.value = { series: [], unit: '%' }
}

async function loadViews() {
  try {
    views.value = await get('/api/compare/views')
  } catch { /* ignore */ }
}

async function loadSeries() {
  if (!selected.value.length) {
    seriesData.value = { series: [], unit: '' }
    return
  }
  try {
    seriesData.value = await post('/api/compare/series', {
      items: selected.value,
      metric: metric.value,
      range: range.value,
    })
  } catch (e) {
    ElMessage.error(e.message)
  }
}

function applyView(v) {
  selected.value = (v.items || []).map((x) => ({ host_id: x.host_id, gpu_index: x.gpu_index }))
  metric.value = v.metric || 'gpu_util'
  range.value = v.range || '6h'
  loadSeries()
}

async function saveCurrent() {
  try {
    const { value } = await ElMessageBox.prompt('给这组跨机监控起个名字（如：多机对比实验）', '保存对比方案')
    if (!value?.trim()) return
    await post('/api/compare/views', {
      name: value.trim(),
      items: selected.value,
      metric: metric.value,
      range: range.value,
    })
    ElMessage.success('方案已保存')
    loadViews()
  } catch (e) {
    if (e !== 'cancel' && e !== 'close' && e?.message) ElMessage.error(e.message)
  }
}

async function removeView(v) {
  try {
    await del(`/api/compare/views/${v.id}`)
    loadViews()
  } catch (e) {
    ElMessage.error(e.message)
  }
}

onMounted(async () => {
  await loadViews()
  if (views.value.length) {
    applyView(views.value[0])
  } else {
    // 默认预选前两台在线主机的 GPU 0 方便即刻出图
    for (const h of store.hosts) {
      if (h.status === 'online' && h.snapshot?.gpus?.length && selected.value.length < 3) {
        selected.value.push({ host_id: h.id, gpu_index: h.snapshot.gpus[0].index })
      }
    }
    loadSeries()
  }
})
</script>

<style scoped>
.cmp-page { display: flex; flex-direction: column; gap: 16px; }
.tools { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }

.saved-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 12px;
  padding-bottom: 10px;
  border-bottom: 1px dashed var(--border-subtle);
}

.view-chip {
  display: inline-flex;
  align-items: center;
  border-radius: 999px;
  border: 1px solid var(--border-accent);
  background: var(--accent-primary-soft);
  overflow: hidden;
}

.vc-name {
  border: none;
  background: transparent;
  color: var(--accent-primary);
  font-size: 12px;
  font-weight: 600;
  padding: 4px 10px;
  cursor: pointer;
}

.vc-del {
  border: none;
  background: transparent;
  color: var(--text-muted);
  padding: 4px 8px 4px 0;
  cursor: pointer;
}

.picker-hosts {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 10px;
}

.ph-group {
  padding: 10px 12px;
  border-radius: 11px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
}

.ph-head { display: flex; align-items: center; gap: 7px; font-size: 13px; margin-bottom: 8px; }
.ph-chips { display: flex; flex-wrap: wrap; gap: 6px; }

.g-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 8px;
  border-radius: 8px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-secondary);
  font-size: 11.5px;
  cursor: pointer;
}

.g-chip.active {
  background: var(--accent-primary);
  border-color: var(--accent-primary);
  color: #fff;
}

.g-chip.active .muted { color: rgba(255, 255, 255, 0.82); }
.small { font-size: 12px; }
.tiny { font-size: 10.5px; }
.muted { color: var(--text-muted); }
</style>
