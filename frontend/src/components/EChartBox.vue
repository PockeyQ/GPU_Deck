<template>
  <div class="echart-box" :style="{ height: height + 'px' }">
    <div ref="el" class="echart-canvas" />
    <div v-if="empty" class="echart-empty">{{ emptyText }}</div>
  </div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts'
import { store } from '../store'

const props = defineProps({
  option: { type: Object, default: () => ({}) },
  height: { type: Number, default: 220 },
  empty: { type: Boolean, default: false },
  emptyText: { type: String, default: '暂无数据' },
})

const emit = defineEmits(['chart-click'])

const el = ref(null)
let chart = null
let ro = null

function render() {
  if (!chart) return
  if (props.empty) {
    chart.clear()
    return
  }
  chart.setOption(props.option || {}, true)
}

onMounted(() => {
  chart = echarts.init(el.value)
  chart.on('click', (params) => emit('chart-click', params))
  render()
  ro = new ResizeObserver(() => {
    chart && chart.resize()
  })
  ro.observe(el.value)
})

onBeforeUnmount(() => {
  if (ro) ro.disconnect()
  if (chart) {
    chart.dispose()
    chart = null
  }
})

watch(() => [props.option, props.empty, store.theme], render, { deep: true })
</script>

<style scoped>
.echart-box {
  position: relative;
  width: 100%;
}

.echart-canvas {
  width: 100%;
  height: 100%;
}

.echart-empty {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--text-muted);
  font-size: 12.5px;
  pointer-events: none;
}
</style>
