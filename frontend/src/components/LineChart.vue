<template>
  <div class="chart-wrap" :style="{ height: height + 'px' }">
    <div ref="el" class="chart-canvas" />
    <div v-if="!hasPoints" class="chart-empty">暂无此时间段的采样数据</div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts'
import { fmtBytes } from '../format'
import { store } from '../store'

const PALETTE = [
  '#0EA5E9', '#10B981', '#8B5CF6', '#F59E0B',
  '#F43F5E', '#14B8A6', '#EC4899', '#6366F1',
]

const props = defineProps({
  series: { type: Array, default: () => [] },
  unit: { type: String, default: '' },
  height: { type: Number, default: 260 },
  zoom: { type: Boolean, default: false },
  area: { type: Boolean, default: true },
})

const el = ref(null)
let chart = null
let ro = null

const hasPoints = computed(() =>
  (props.series || []).some((s) => (s.points || []).length > 0)
)

function fmtVal(v) {
  if (v === null || v === undefined) return '-'
  if (props.unit === 'bytes') return fmtBytes(v)
  return v + (props.unit ? ' ' + props.unit : '')
}

function render() {
  if (!chart) return
  const dark = store.theme === 'dark'
  const isBytes = props.unit === 'bytes'
  const isPct = props.unit === '%'

  const textColor = dark ? '#8A9BB5' : '#64748B'
  const gridColor = dark ? 'rgba(49, 68, 103, 0.45)' : 'rgba(203, 213, 225, 0.7)'
  const tipBg = dark ? '#182336' : '#FFFFFF'
  const tipBorder = dark ? '#314467' : '#D8E2EE'
  const tipText = dark ? '#E8EEF7' : '#0F172A'

  const series = (props.series || []).map((s, idx) => {
    const color = PALETTE[idx % PALETTE.length]
    const showArea = props.area && (props.series || []).length <= 4
    return {
      name: s.name,
      type: 'line',
      smooth: 0.25,
      showSymbol: false,
      symbolSize: 5,
      sampling: 'lttb',
      data: (s.points || []).map((p) => [p[0] * 1000, p[1]]),
      itemStyle: { color },
      lineStyle: { width: 1.8, color },
      areaStyle: showArea
        ? {
            color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: color + (dark ? '33' : '2A') },
              { offset: 1, color: color + '02' },
            ]),
          }
        : undefined,
    }
  })

  chart.setOption(
    {
      animation: false,
      color: PALETTE,
      grid: {
        left: 60,
        right: 16,
        top: 34,
        bottom: props.zoom ? 54 : 26,
      },
      legend: {
        top: 0,
        left: 0,
        type: 'scroll',
        icon: 'roundRect',
        itemWidth: 10,
        itemHeight: 4,
        textStyle: { color: textColor, fontSize: 11 },
        pageIconColor: textColor,
        pageTextStyle: { color: textColor },
      },
      tooltip: {
        trigger: 'axis',
        backgroundColor: tipBg,
        borderColor: tipBorder,
        borderWidth: 1,
        textStyle: { color: tipText, fontSize: 12, fontFamily: 'Consolas, monospace' },
        valueFormatter: (v) => fmtVal(v),
      },
      xAxis: {
        type: 'time',
        axisLine: { lineStyle: { color: gridColor } },
        axisTick: { show: false },
        axisLabel: { color: textColor, fontSize: 11, hideOverlap: true },
        splitLine: { show: false },
      },
      yAxis: {
        type: 'value',
        min: 0,
        max: isPct ? (v) => (v.max <= 100 ? 100 : undefined) : undefined,
        axisLabel: {
          color: textColor,
          fontSize: 11,
          formatter: (v) => (isBytes ? fmtBytes(v) : v + (isPct ? '%' : '')),
        },
        splitLine: { lineStyle: { color: gridColor, type: 'dashed' } },
      },
      dataZoom: props.zoom
        ? [
            { type: 'inside' },
            {
              type: 'slider',
              height: 18,
              bottom: 6,
              borderColor: gridColor,
              fillerColor: dark ? 'rgba(56,189,248,0.16)' : 'rgba(2,132,199,0.14)',
              textStyle: { color: textColor, fontSize: 10 },
            },
          ]
        : [],
      series,
    },
    true
  )
}

onMounted(() => {
  chart = echarts.init(el.value)
  render()
  ro = new ResizeObserver(() => {
    chart && chart.resize()
  })
  ro.observe(el.value)
})

onBeforeUnmount(() => {
  if (ro) ro.disconnect()
  chart && chart.dispose()
  chart = null
})

watch(() => [props.series, props.unit, props.zoom, store.theme], render, { deep: true })
</script>

<style scoped>
.chart-wrap {
  position: relative;
  width: 100%;
}

.chart-canvas {
  width: 100%;
  height: 100%;
}

.chart-empty {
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
