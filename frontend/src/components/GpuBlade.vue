<template>
  <div class="blade" :class="[stateClass, { compact, 'has-mine': hasMine }]">
    <div class="blade-top">
      <div class="blade-id">
        <span class="dot" />
        <span class="gpu-idx mono">GPU {{ gpu.index }}</span>
        <span class="gpu-model" :title="gpu.name || ''">{{ shortGpuName(gpu.name) }}</span>
      </div>
      <div class="blade-badges">
        <span v-if="hasMine" class="chip chip-mine">我的</span>
        <span v-else-if="idle" class="chip chip-idle">空闲</span>
        <span v-else-if="hot" class="chip chip-hot">高温</span>
        <button
          class="copy-btn"
          :title="`复制 CUDA_VISIBLE_DEVICES=${gpu.index}`"
          @click.stop="copyCuda"
        >
          <Icon :name="copied ? 'check' : 'copy'" :size="12" />
        </button>
      </div>
    </div>

    <!-- Visual Core: Circular Util Dial + VRAM Bar & Thermal/Power Capsules -->
    <div class="blade-visual">
      <GaugeRing
        :value="utilPct"
        :size="compact ? 54 : 60"
        :stroke="compact ? 5 : 5.5"
        :color="utilColor(gpu.util)"
        label="算力"
      />

      <div class="blade-right">
        <div class="vram-head num">
          <span class="v-k">显存</span>
          <span class="v-pct" :style="{ color: memColor(vramPct) }">{{ vramPct }}%</span>
        </div>
        <div class="vram-track">
          <div
            class="vram-fill"
            :style="{ width: vramPct + '%', background: memColor(vramPct) }"
          />
        </div>
        <div class="vram-nums num">
          <span>{{ fmtGiB(gpu.mem_used) }}/{{ fmtGiB(gpu.mem_total) }}</span>
          <span v-if="idle" class="free-hi">余 {{ fmtGiB(freeBytes) }}</span>
        </div>

        <div class="capsules num">
          <span class="cap" :class="tempClass" title="温度">
            {{ gpu.temp != null ? Math.round(gpu.temp) + '°C' : '-' }}
          </span>
          <span class="cap" title="功耗">
            {{ gpu.power != null ? Math.round(gpu.power) + 'W' : '-' }}<template v-if="!compact && gpu.power_limit">/{{ Math.round(gpu.power_limit) }}</template>
          </span>
          <span v-if="!compact && gpu.fan != null" class="cap" title="风扇">
            {{ Math.round(gpu.fan) }}%风
          </span>
        </div>
      </div>
    </div>

    <!-- Compact Owner, Reservation Tag, or Copy Pill -->
    <div v-if="activeRes" class="res-tag" :title="`预约：${activeRes.username} · ${activeRes.title}（至 ${fmtShortTime(activeRes.end_ts)}）`">
      <Icon name="calendar" :size="11" />
      <span>{{ activeRes.username }} · {{ activeRes.title }}</span>
    </div>
    <div v-if="owners.length" class="blade-foot">
      <span
        v-for="o in owners.slice(0, compact ? 2 : 3)"
        :key="o.user"
        class="owner-chip"
        :class="{ mine: o.isMine }"
        :title="`${o.user} · ${o.count} 进程 · ${fmtGiB(o.mem)}`"
      >
        {{ o.user }} <b class="num">{{ fmtGiB(o.mem) }}</b>
      </span>
      <span v-if="owners.length > (compact ? 2 : 3)" class="more-chip num">
        +{{ owners.length - (compact ? 2 : 3) }}
      </span>
    </div>
    <button v-else-if="idle" class="idle-action" @click.stop="copyCuda">
      <Icon :name="copied ? 'check' : 'copy'" :size="11" />
      <span>{{ copied ? '已复制卡号' : `复制 GPU ${gpu.index}` }}</span>
    </button>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'
import {
  copyText,
  fmtGiB,
  fmtShortTime,
  gpuFreeBytes,
  isGpuIdle,
  memColor,
  memPct,
  shortGpuName,
  utilColor,
} from '../format'
import GaugeRing from './GaugeRing.vue'
import Icon from './Icon.vue'

const props = defineProps({
  gpu: { type: Object, required: true },
  procs: { type: Array, default: () => [] },
  reservations: { type: Array, default: () => [] },
  hostName: { type: String, default: '' },
  compact: { type: Boolean, default: false },
})

const activeRes = computed(() =>
  (props.reservations || []).find(
    (r) => r.status === 'active' && (r.gpu_indices || []).includes(props.gpu.index)
  ) || null
)

const copied = ref(false)

const vramPct = computed(() => memPct(props.gpu))
const utilPct = computed(() => Math.min(100, Math.max(0, Math.round(props.gpu.util || 0))))
const freeBytes = computed(() => gpuFreeBytes(props.gpu))
const idle = computed(() => isGpuIdle(props.gpu))
const hot = computed(() => (props.gpu.temp ?? 0) >= 82)

const tempClass = computed(() => {
  const t = props.gpu.temp ?? 0
  if (t >= 82) return 'cap-hot'
  if (t >= 68) return 'cap-warm'
  return 'cap-cool'
})

const gpuProcs = computed(() =>
  (props.procs || []).filter((p) => p.gpu_index === props.gpu.index)
)

const owners = computed(() => {
  const map = new Map()
  for (const p of gpuProcs.value) {
    const u = p.user || 'unknown'
    const cur = map.get(u) || { user: u, mem: 0, count: 0, isMine: false }
    cur.mem += p.mem || 0
    cur.count += 1
    if (p.is_mine) cur.isMine = true
    map.set(u, cur)
  }
  return Array.from(map.values()).sort((a, b) => b.mem - a.mem)
})

const hasMine = computed(() => owners.value.some((o) => o.isMine))

const stateClass = computed(() => {
  if (hot.value || vramPct.value >= 92) return 'state-hot'
  if (idle.value) return 'state-idle'
  if (utilPct.value >= 70 || vramPct.value >= 70) return 'state-load'
  return 'state-active'
})

async function copyCuda() {
  const txt = `CUDA_VISIBLE_DEVICES=${props.gpu.index}`
  try {
    await copyText(txt)
    copied.value = true
    ElMessage.success(`已复制 ${props.hostName ? props.hostName + ' ' : ''}${txt}`)
    setTimeout(() => { copied.value = false }, 1600)
  } catch {
    ElMessage.error('复制失败')
  }
}
</script>

<style scoped>
.blade {
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  border-radius: 13px;
  padding: 10px 11px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  transition: border-color 160ms ease, transform 160ms ease, box-shadow 160ms ease;
}

.blade:hover {
  border-color: var(--border-strong);
  transform: translateY(-1px);
  box-shadow: var(--shadow-card);
}

.blade.state-idle {
  background: linear-gradient(155deg, var(--bg-surface) 0%, rgba(16, 185, 129, 0.055) 100%);
  border-color: rgba(16, 185, 129, 0.25);
}

.blade.has-mine {
  border-color: var(--border-accent);
  background: linear-gradient(155deg, var(--bg-surface) 0%, rgba(14, 165, 233, 0.06) 100%);
}

.blade.state-hot {
  border-color: rgba(244, 63, 94, 0.3);
}

.blade-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}

.blade-id {
  display: flex;
  align-items: center;
  gap: 5px;
  min-width: 0;
}

.dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex-shrink: 0;
  background: var(--accent-primary);
}

.blade.state-idle .dot { background: var(--accent-idle); }
.blade.state-load .dot { background: var(--accent-load); }
.blade.state-hot .dot { background: var(--accent-hot); }

.gpu-idx {
  font-size: 12px;
  font-weight: 700;
  color: var(--text-primary);
  white-space: nowrap;
}

.gpu-model {
  font-size: 11px;
  color: var(--text-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.blade-badges {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
}

.chip {
  font-size: 10px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 999px;
}

.chip-idle { background: var(--accent-idle-soft); color: var(--accent-idle); }
.chip-mine { background: var(--accent-primary-soft); color: var(--accent-primary); }
.chip-hot { background: var(--accent-hot-soft); color: var(--accent-hot); }

.copy-btn {
  width: 22px;
  height: 22px;
  border-radius: 6px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--text-muted);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}

.copy-btn:hover {
  background: var(--bg-surface);
  border-color: var(--border-subtle);
  color: var(--accent-primary);
}

.blade-visual {
  display: flex;
  align-items: center;
  gap: 10px;
}

.blade-right {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.vram-head {
  display: flex;
  justify-content: space-between;
  font-size: 11px;
}

.v-k { color: var(--text-muted); }
.v-pct { font-weight: 700; }

.vram-track {
  height: 7px;
  border-radius: 99px;
  background: var(--bg-inset);
  overflow: hidden;
}

.vram-fill {
  height: 100%;
  border-radius: 99px;
  transition: width 280ms ease;
}

.vram-nums {
  display: flex;
  justify-content: space-between;
  font-size: 10.5px;
  color: var(--text-secondary);
}

.free-hi {
  color: var(--accent-idle);
  font-weight: 600;
}

.capsules {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-top: 2px;
}

.cap {
  font-size: 10.5px;
  padding: 1px 6px;
  border-radius: 6px;
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  color: var(--text-secondary);
}

.cap-cool { color: var(--accent-idle); background: var(--accent-idle-soft); border-color: transparent; }
.cap-warm { color: var(--accent-load); background: var(--accent-load-soft); border-color: transparent; }
.cap-hot { color: var(--accent-hot); background: var(--accent-hot-soft); border-color: transparent; font-weight: 600; }

.blade-foot {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.owner-chip {
  font-size: 10.5px;
  padding: 2px 7px;
  border-radius: 999px;
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  color: var(--text-secondary);
}

.owner-chip b {
  font-weight: 600;
  margin-left: 3px;
  color: var(--text-muted);
}

.owner-chip.mine {
  background: var(--accent-primary-soft);
  border-color: var(--border-accent);
  color: var(--accent-primary);
}

.owner-chip.mine b { color: var(--accent-primary); }

.more-chip {
  font-size: 10.5px;
  color: var(--text-muted);
  padding: 2px 4px;
}

.idle-action {
  align-self: flex-start;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 8px;
  border-radius: 999px;
  border: 1px dashed rgba(16, 185, 129, 0.45);
  background: var(--accent-idle-soft);
  color: var(--accent-idle);
  font-size: 10.5px;
  font-weight: 600;
  cursor: pointer;
}

.idle-action:hover {
  background: var(--accent-idle);
  color: #fff;
  border-style: solid;
}

.res-tag {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 7px;
  border-radius: 6px;
  background: var(--accent-violet-soft);
  color: var(--accent-violet);
  font-size: 10.5px;
  font-weight: 600;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
</style>
