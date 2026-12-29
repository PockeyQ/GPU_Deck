<template>
  <div v-if="snap" class="host-summary">
    <!-- Visual GPU Ring Blades -->
    <div v-if="gpus.length" class="blades-grid" :class="{ dense: gpus.length >= 6 && compact }">
      <GpuBlade
        v-for="g in gpus"
        :key="g.index"
        :gpu="g"
        :procs="snap.gpu_procs || []"
        :reservations="host.active_reservations || []"
        :host-name="host.name"
        :compact="compact"
      />
    </div>
    <div v-else class="no-gpu">
      <Icon name="alert" :size="15" />
      <span>未检测到 GPU{{ (snap.errors || []).length ? '：' + snap.errors.join('; ') : '' }}</span>
    </div>

    <!-- Visual System Mini-Rings Strip -->
    <div class="rings-strip" :class="{ compact }">
      <div class="rs-item">
        <GaugeRing
          :value="snap.cpu?.pct || 0"
          :size="42"
          :stroke="4"
          :color="utilColor(snap.cpu?.pct)"
        />
        <div class="rs-info">
          <span class="rs-k">CPU</span>
          <span class="rs-v num">{{ snap.cpu?.cores || '-' }}核 · 负载 {{ load1 }}</span>
        </div>
      </div>

      <div class="rs-item">
        <GaugeRing
          :value="hostMemPctNum"
          :size="42"
          :stroke="4"
          :color="memColor(hostMemPctNum)"
        />
        <div class="rs-info">
          <span class="rs-k">内存</span>
          <span class="rs-v num">{{ fmtGiB(snap.mem?.used) }}/{{ fmtGiB(snap.mem?.total) }}</span>
        </div>
      </div>

      <div v-if="topDisk" class="rs-item" :title="`${topDisk.mount} (${topDisk.dev})`">
        <GaugeRing
          :value="topDisk.pct || 0"
          :size="42"
          :stroke="4"
          :color="diskStatus(topDisk.pct)"
        />
        <div class="rs-info">
          <span class="rs-k mono">{{ topDisk.mount }}</span>
          <span class="rs-v num">{{ fmtBytes(topDisk.used) }}/{{ fmtBytes(topDisk.total) }}</span>
        </div>
      </div>

      <div class="rs-item compact-stat">
        <div class="rs-info">
          <span class="rs-k">运行 {{ fmtDuration(snap.uptime) }}</span>
          <div class="rs-pills">
            <span class="pill pill-muted num">{{ (snap.gpu_procs || []).length }} 任务</span>
            <span v-if="mineCount" class="pill pill-primary num">我 {{ mineCount }}</span>
          </div>
        </div>
      </div>
    </div>

    <!-- Stacked Visual User Storage Ribbon -->
    <div v-if="showStorage && storageDirs.length" class="storage-ribbon">
      <div class="sr-head">
        <span>目录存储分布</span>
        <span class="muted num">{{ fmtBytes(totalStorageBytes) }} · {{ fmtRel(storage.ts) }}</span>
      </div>
      <div class="sr-bar">
        <div
          v-for="(s, idx) in storageDirs"
          :key="s.path"
          class="sr-seg"
          :style="{
            width: Math.max(4, (100 * (s.bytes || 0)) / totalStorageBytes) + '%',
            background: SEG_COLORS[idx % SEG_COLORS.length],
          }"
          :title="`${s.user}: ${fmtBytes(s.bytes)} (${s.path})`"
        />
      </div>
      <div class="sr-legend">
        <span v-for="(s, idx) in storageDirs" :key="s.path" class="sr-item">
          <i :style="{ background: SEG_COLORS[idx % SEG_COLORS.length] }" />
          <span>{{ s.user }}</span>
          <b class="num">{{ fmtBytes(s.bytes) }}</b>
        </span>
      </div>
    </div>
  </div>
  <div v-else class="muted">暂无采集数据</div>
</template>

<script setup>
import { computed } from 'vue'
import {
  diskStatus,
  fmtBytes,
  fmtDuration,
  fmtGiB,
  fmtRel,
  memColor,
  utilColor,
} from '../format'
import GaugeRing from './GaugeRing.vue'
import GpuBlade from './GpuBlade.vue'
import Icon from './Icon.vue'

const SEG_COLORS = ['#0EA5E9', '#10B981', '#8B5CF6', '#F59E0B', '#EC4899', '#14B8A6']

const props = defineProps({
  host: { type: Object, required: true },
  compact: { type: Boolean, default: true },
  showStorage: { type: Boolean, default: true },
})

const snap = computed(() => props.host.snapshot || null)
const storage = computed(() => props.host.storage || {})
const gpus = computed(() => snap.value?.gpus || [])

const localDisks = computed(() =>
  (snap.value?.disks || []).filter((d) => !d.remote).sort((a, b) => (b.pct || 0) - (a.pct || 0))
)
const topDisk = computed(() => localDisks.value[0] || null)

const hostMemPctNum = computed(() => {
  const m = snap.value?.mem
  if (!m || !m.total) return 0
  return Math.min(100, (100 * m.used) / m.total)
})

const load1 = computed(() => {
  const l = snap.value?.load
  return l && l[0] != null ? Number(l[0]).toFixed(1) : '-'
})

const mineCount = computed(
  () => (snap.value?.gpu_procs || []).filter((p) => p.is_mine).length
)

const storageDirs = computed(() =>
  (storage.value.dirs || [])
    .filter((d) => d.ok && d.bytes > 0)
    .slice()
    .sort((a, b) => (b.bytes || 0) - (a.bytes || 0))
    .slice(0, 5)
)

const totalStorageBytes = computed(() =>
  Math.max(1, storageDirs.value.reduce((acc, s) => acc + (s.bytes || 0), 0))
)
</script>

<style scoped>
.host-summary {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.blades-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(210px, 1fr));
  gap: 9px;
}

.blades-grid.dense {
  grid-template-columns: repeat(auto-fill, minmax(195px, 1fr));
  gap: 8px;
}

.no-gpu {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  border-radius: 10px;
  background: var(--bg-elevated);
  color: var(--text-muted);
  font-size: 12.5px;
}

.rings-strip {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 8px;
}

.rings-strip.compact {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

.rs-item {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 8px 10px;
  border-radius: 11px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  min-width: 0;
}

.rs-info {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.rs-k {
  font-size: 11px;
  font-weight: 600;
  color: var(--text-secondary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.rs-v {
  font-size: 11px;
  color: var(--text-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.rs-pills {
  display: flex;
  gap: 4px;
  flex-wrap: wrap;
}

.storage-ribbon {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding-top: 6px;
  border-top: 1px dashed var(--border-subtle);
}

.sr-head {
  display: flex;
  justify-content: space-between;
  font-size: 11.5px;
  font-weight: 600;
  color: var(--text-secondary);
}

.sr-bar {
  height: 8px;
  border-radius: 99px;
  background: var(--bg-inset);
  overflow: hidden;
  display: flex;
  gap: 2px;
}

.sr-seg {
  height: 100%;
  border-radius: 99px;
}

.sr-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 12px;
  font-size: 11px;
  color: var(--text-secondary);
}

.sr-item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.sr-item i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
}

.sr-item b {
  font-weight: 600;
  color: var(--text-muted);
}

.muted { color: var(--text-muted); }

@media (max-width: 900px) {
  .rings-strip {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
