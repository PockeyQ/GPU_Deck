<template>
  <el-dialog
    v-model="store.cmdPaletteOpen"
    width="560px"
    top="10vh"
    :show-close="false"
    class="palette-dialog"
    @opened="onOpened"
  >
    <div class="pal-box">
      <div class="pal-input-row">
        <Icon name="search" :size="16" style="color: var(--accent-primary)" />
        <input
          ref="inputRef"
          v-model="query"
          class="pal-input"
          placeholder="搜索页面、节点（如 gpu-01 终端 / gpu-02 文件）、成员或快捷操作…"
          @keydown.down.prevent="move(1)"
          @keydown.up.prevent="move(-1)"
          @keydown.enter.prevent="runSelected"
          @keydown.esc="store.cmdPaletteOpen = false"
        />
        <span class="kbd mono">ESC</span>
      </div>

      <div class="pal-list">
        <button
          v-for="(item, idx) in filtered"
          :key="item.key"
          class="pal-item"
          :class="{ active: idx === cursor }"
          @mouseenter="cursor = idx"
          @click="execute(item)"
        >
          <span class="pal-ico"><Icon :name="item.icon" :size="15" /></span>
          <div class="pal-text">
            <div class="pal-title">{{ item.title }}</div>
            <div v-if="item.sub" class="pal-sub">{{ item.sub }}</div>
          </div>
          <span v-if="item.tag" class="pill pill-muted mono">{{ item.tag }}</span>
        </button>

        <div v-if="!filtered.length" class="pal-empty">没有匹配的结果</div>
      </div>

      <div class="pal-foot">
        <span><b class="kbd mono">↑↓</b> 选择</span>
        <span><b class="kbd mono">↵</b> 执行</span>
        <span><b class="kbd mono">Ctrl+K</b> 随时呼出</span>
      </div>
    </div>
  </el-dialog>
</template>

<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { copyText, gpuFreeBytes, isGpuIdle, shortGpuName } from '../format'
import { refreshHosts, store, toggleTheme } from '../store'
import Icon from './Icon.vue'

const router = useRouter()
const inputRef = ref(null)
const query = ref('')
const cursor = ref(0)

const allItems = computed(() => {
  const items = [
    { key: 'nav-dash', title: '集群总览', sub: '图表大屏、节点卡片与 GPU 矩阵', icon: 'grid', tag: '页面', run: () => router.push('/') },
    { key: 'nav-cal', title: '显卡日历与预约', sub: '未来软预约日历 / 管理员算力周月报', icon: 'calendar', tag: '页面', run: () => router.push('/calendar') },
    { key: 'nav-proc', title: '任务与算力榜', sub: '全集群 GPU 进程与成员占用排行', icon: 'activity', tag: '页面', run: () => router.push('/processes') },
    { key: 'nav-cmp', title: '自由监控对比', sub: '跨节点任选多张 GPU 同屏对比曲线', icon: 'compare', tag: '页面', run: () => router.push('/compare') },
    { key: 'nav-hlth', title: '硬件体检中心', sub: 'GPU 掉卡/PCIe/Xid、内存 ECC、CPU、硬盘 SMART', icon: 'heart', tag: '页面', run: () => router.push('/health') },
    { key: 'nav-stor', title: '磁盘空间治理', sub: '水位统计与我的大目录缓存定位', icon: 'disk', tag: '页面', run: () => router.push('/storage') },
    { key: 'nav-agent', title: 'Agent 接入中心', sub: 'Codex / Claude Code / MCP 令牌与配置模板', icon: 'bot', tag: '页面', run: () => router.push('/agent') },
    { key: 'nav-cred', title: '我的 SSH 凭据', sub: '单台或批量配置服务器 SSH 账号', icon: 'key', tag: '页面', run: () => router.push('/credentials') },
  ]
  if (store.user?.is_admin) {
    items.push({ key: 'nav-admin', title: '系统管理中心', sub: '主机、用户、跨机开号、公告维护与审计', icon: 'shield', tag: '管理', run: () => router.push('/admin') })
  }

  // Quick idle finder actions
  items.push({
    key: 'act-best-idle',
    title: '一键复制当前最空闲显卡卡号',
    sub: '自动避开维护节点，按最大剩余显存挑选',
    icon: 'copy',
    tag: '快捷',
    run: async () => {
      let best = null
      for (const h of store.hosts) {
        if (h.status !== 'online' || h.in_maintenance) continue
        for (const g of h.snapshot?.gpus || []) {
          if (!isGpuIdle(g)) continue
          const f = gpuFreeBytes(g)
          if (!best || f > best.f) best = { h, g, f }
        }
      }
      if (!best) {
        ElMessage.warning('当前暂无空闲显卡')
        return
      }
      const txt = `CUDA_VISIBLE_DEVICES=${best.g.index}`
      await copyText(txt)
      ElMessage.success(`推荐 ${best.h.name} · ${shortGpuName(best.g.name)}，已复制 ${txt}`)
    },
  })
  items.push({
    key: 'act-theme',
    title: store.theme === 'dark' ? '切换明亮小清新主题' : '切换夜间护眼模式',
    sub: '实时切换界面明暗风格',
    icon: store.theme === 'dark' ? 'sun' : 'moon',
    tag: '主题',
    run: () => toggleTheme(),
  })
  items.push({
    key: 'act-refresh',
    title: '立即刷新全部节点数据',
    sub: '拉取最新 GPU 与健康快照',
    icon: 'refresh',
    tag: '操作',
    run: () => refreshHosts(false),
  })

  // Per-host quick links
  for (const h of store.hosts) {
    const idleCnt = (h.snapshot?.gpus || []).filter((g) => isGpuIdle(g)).length
    const tot = (h.snapshot?.gpus || []).length
    items.push({
      key: `h-det-${h.id}`,
      title: `节点 ${h.name} 详情与曲线`,
      sub: `${h.ip} · ${idleCnt}/${tot} 空闲${h.note ? ' · ' + h.note : ''}`,
      icon: 'server',
      tag: h.name,
      run: () => router.push(`/host/${h.id}`),
    })
    items.push({
      key: `h-term-${h.id}`,
      title: `打开 ${h.name} Web 终端 / tmux`,
      sub: `${h.ip}:${h.ssh_port}`,
      icon: 'terminal',
      tag: '终端',
      run: () => router.push(`/host/${h.id}/terminal`),
    })
    items.push({
      key: `h-file-${h.id}`,
      title: `打开 ${h.name} 文件与日志追踪`,
      sub: `${h.ip} SFTP 家目录`,
      icon: 'folder',
      tag: '文件',
      run: () => router.push(`/host/${h.id}/files`),
    })
  }
  return items
})

const filtered = computed(() => {
  const q = query.value.trim().toLowerCase()
  if (!q) return allItems.value.slice(0, 12)
  const toks = q.split(/\s+/).filter(Boolean)
  return allItems.value
    .filter((it) => {
      const hay = `${it.title} ${it.sub || ''} ${it.tag || ''}`.toLowerCase()
      return toks.every((t) => hay.includes(t))
    })
    .slice(0, 16)
})

watch(query, () => { cursor.value = 0 })

function onOpened() {
  query.value = ''
  cursor.value = 0
  nextTick(() => inputRef.value?.focus())
}

function move(delta) {
  if (!filtered.value.length) return
  cursor.value = (cursor.value + delta + filtered.value.length) % filtered.value.length
}

function execute(item) {
  store.cmdPaletteOpen = false
  item.run()
}

function runSelected() {
  if (filtered.value[cursor.value]) execute(filtered.value[cursor.value])
}
</script>

<style scoped>
.pal-box {
  display: flex;
  flex-direction: column;
}

.pal-input-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 4px 4px 12px;
  border-bottom: 1px solid var(--border-subtle);
}

.pal-input {
  flex: 1;
  border: none;
  outline: none;
  background: transparent;
  color: var(--text-primary);
  font-size: 14.5px;
}

.pal-list {
  max-height: 360px;
  overflow-y: auto;
  padding: 8px 0;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.pal-item {
  display: flex;
  align-items: center;
  gap: 11px;
  width: 100%;
  padding: 9px 11px;
  border-radius: 10px;
  border: 1px solid transparent;
  background: transparent;
  text-align: left;
  cursor: pointer;
}

.pal-item.active {
  background: var(--accent-primary-soft);
  border-color: var(--border-accent);
}

.pal-ico {
  width: 30px;
  height: 30px;
  border-radius: 8px;
  background: var(--bg-elevated);
  color: var(--accent-primary);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.pal-text {
  flex: 1;
  min-width: 0;
}

.pal-title {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--text-primary);
}

.pal-sub {
  font-size: 11.5px;
  color: var(--text-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.pal-empty {
  padding: 28px;
  text-align: center;
  color: var(--text-muted);
  font-size: 13px;
}

.pal-foot {
  padding-top: 10px;
  border-top: 1px solid var(--border-subtle);
  display: flex;
  gap: 16px;
  font-size: 11.5px;
  color: var(--text-muted);
}

.kbd {
  font-size: 10.5px;
  padding: 1px 6px;
  border-radius: 5px;
  border: 1px solid var(--border-strong);
  background: var(--bg-elevated);
  color: var(--text-secondary);
}
</style>
