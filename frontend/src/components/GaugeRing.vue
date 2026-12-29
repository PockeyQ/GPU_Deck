<template>
  <div class="ring-wrap" :style="{ width: size + 'px', height: size + 'px' }">
    <svg :width="size" :height="size" :viewBox="`0 0 ${size} ${size}`" class="ring-svg">
      <circle
        class="ring-track"
        :cx="half"
        :cy="half"
        :r="radius"
        fill="none"
        :stroke-width="stroke"
      />
      <circle
        class="ring-arc"
        :cx="half"
        :cy="half"
        :r="radius"
        fill="none"
        :stroke="color"
        :stroke-width="stroke"
        stroke-linecap="round"
        :stroke-dasharray="circumference"
        :stroke-dashoffset="dashOffset"
      />
    </svg>
    <div class="ring-center">
      <span class="ring-val num" :style="{ fontSize: valFontSize + 'px', color: valueColor || 'var(--text-primary)' }">
        {{ displayText }}
      </span>
      <span v-if="label" class="ring-lbl">{{ label }}</span>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  value: { type: Number, default: 0 },
  size: { type: Number, default: 56 },
  stroke: { type: Number, default: 5 },
  color: { type: String, default: 'var(--accent-primary)' },
  valueColor: { type: String, default: '' },
  label: { type: String, default: '' },
  text: { type: String, default: '' },
})

const half = computed(() => props.size / 2)
const radius = computed(() => Math.max(4, half.value - props.stroke / 2 - 1))
const circumference = computed(() => 2 * Math.PI * radius.value)
const clamped = computed(() => Math.min(100, Math.max(0, Number(props.value) || 0)))
const dashOffset = computed(() => circumference.value * (1 - clamped.value / 100))
const valFontSize = computed(() => Math.max(10, Math.round(props.size * 0.23)))
const displayText = computed(() => props.text || `${Math.round(clamped.value)}%`)
</script>

<style scoped>
.ring-wrap {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.ring-svg {
  transform: rotate(-90deg);
}

.ring-track {
  stroke: var(--bg-inset);
}

.ring-arc {
  transition: stroke-dashoffset 320ms ease, stroke 200ms ease;
}

.ring-center {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  line-height: 1.05;
  pointer-events: none;
}

.ring-val {
  font-weight: 700;
}

.ring-lbl {
  font-size: 9.5px;
  color: var(--text-muted);
  margin-top: 1px;
}
</style>
