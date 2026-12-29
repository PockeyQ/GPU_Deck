<template>
  <div class="shell" :class="{ collapsed: store.sidebarCollapsed }">
    <div v-if="mobileNavOpen" class="mobile-mask" @click="mobileNavOpen = false" />

    <!-- Left Navigation Rail -->
    <aside class="rail" :class="{ 'mobile-open': mobileNavOpen }">
      <div class="rail-brand" @click="go('/')">
        <div class="brand-mark">
          <Icon name="gpu" :size="18" />
        </div>
        <div v-if="!store.sidebarCollapsed" class="brand-text">
          <div class="brand-name">GPU DECK</div>
          <div class="brand-sub">LAB COMPUTE v3</div>
        </div>
      </div>

      <div class="rail-scroll">
        <div v-for="group in navGroups" :key="group.label" class="rail-section">
          <div v-if="!store.sidebarCollapsed" class="section-label">{{ group.label }}</div>
          <button
            v-for="item in group.items"
            :key="item.path"
            class="nav-item"
            :class="{ active: isNavActive(item.path) }"
            :title="store.sidebarCollapsed ? item.label : ''"
            @click="go(item.path)"
          >
            <Icon :name="item.icon" :size="16" />
            <span v-if="!store.sidebarCollapsed" class="nav-label">{{ item.label }}</span>
            <span
              v-if="!store.sidebarCollapsed && item.badge"
              class="nav-badge num"
              :class="item.badgeClass"
            >
              {{ item.badge }}
            </span>
          </button>
        </div>

        <!-- Live Nodes Roster -->
        <div class="rail-section nodes-section">
          <div v-if="!store.sidebarCollapsed" class="section-head">
            <span class="section-label">计算节点</span>
            <span class="section-count num">
              {{ clusterStats.onlineHosts }}/{{ clusterStats.totalHosts }}
            </span>
          </div>

          <div
            v-for="h in store.hosts"
            :key="h.id"
            class="node-row"
            :class="{ active: activeHostId === h.id }"
            :title="nodeTooltip(h)"
            @click="go(`/host/${h.id}`)"
          >
            <span class="beacon" :class="[h.status, h.status === 'online' ? 'pulse' : '']" />
            <template v-if="!store.sidebarCollapsed">
              <div class="node-main">
                <div class="node-top">
                  <span class="node-name">
                    {{ h.name }}
                    <span v-if="h.in_maintenance" class="maint-tag">维护</span>
                  </span>
                  <span class="node-free num" :class="nodeFreeClass(h)">
                    {{ nodeFreeLabel(h) }}
                  </span>
                </div>
                <div class="node-bar">
                  <div
                    class="node-bar-fill"
                    :style="{ width: hostVramPct(h) + '%', background: hostBarColor(h) }"
                  />
                </div>
              </div>
              <div class="node-quick" @click.stop>
                <button class="mini-btn" title="Web 终端" @click="go(`/host/${h.id}/terminal`)">
                  <Icon name="terminal" :size="13" />
                </button>
                <button class="mini-btn" title="文件管理" @click="go(`/host/${h.id}/files`)">
                  <Icon name="folder" :size="13" />
                </button>
              </div>
            </template>
            <span v-else class="node-short num">{{ h.name.slice(0, 3) }}</span>
          </div>
        </div>
      </div>

      <div class="rail-foot">
        <button class="collapse-btn" @click="toggleSidebar" :title="store.sidebarCollapsed ? '展开侧边栏' : '收起侧边栏'">
          <Icon name="panel-left" :size="15" />
          <span v-if="!store.sidebarCollapsed">收起侧边栏</span>
        </button>
      </div>
    </aside>

    <!-- Main Column -->
    <div class="content-col">
      <header class="topbar">
        <div class="topbar-left">
          <button class="icon-btn mobile-only" aria-label="打开菜单" @click="mobileNavOpen = !mobileNavOpen">
            <Icon name="panel-left" :size="18" />
          </button>
          <div class="crumb">
            <span class="crumb-title">{{ pageTitle }}</span>
            <span v-if="currentHost" class="crumb-meta num">
              <span class="beacon" :class="currentHost.status" />
              {{ currentHost.name }} · {{ currentHost.ip }}:{{ currentHost.ssh_port }}
            </span>
          </div>
        </div>

        <div class="topbar-right">
          <!-- Ctrl+K Command Palette Trigger -->
          <button class="cmd-trigger" @click="store.cmdPaletteOpen = true" title="快捷命令面板 (Ctrl+K)">
            <Icon name="search" :size="14" />
            <span>快捷跳转…</span>
            <kbd class="mono">Ctrl K</kbd>
          </button>

          <!-- Idle GPU Radar Popover -->
          <el-popover placement="bottom-end" :width="280" trigger="click">
            <template #reference>
              <button
                class="icon-btn"
                :class="{ 'radar-on': store.radar.enabled }"
                title="空卡提醒雷达"
              >
                <Icon name="radar" :size="16" />
              </button>
            </template>
            <div class="radar-box">
              <div class="rb-head">
                <b>空卡提醒雷达</b>
                <el-switch v-model="store.radar.enabled" size="small" @change="saveRadarConfig" />
              </div>
              <p class="rb-desc">开启后，轮询发现新空闲显卡时会立即通过浏览器桌面弹窗提醒你。</p>
              <div class="rb-row">
                <span>最小剩余显存 (GB)</span>
                <el-input-number v-model="store.radar.minVramGb" :min="4" :max="80" size="small" @change="saveRadarConfig" />
              </div>
              <div class="rb-row">
                <span>限定卡型</span>
                <el-input v-model="store.radar.model" size="small" placeholder="不限，如 A100 / 4090" style="width: 135px" @change="saveRadarConfig" />
              </div>
            </div>
          </el-popover>

          <!-- Auto-refresh -->
          <div class="refresh-group">
            <button
              class="icon-btn"
              :class="{ spinning: store.hostsLoading }"
              :title="updatedTitle"
              @click="manualRefresh"
            >
              <Icon name="refresh" :size="15" />
            </button>
            <el-dropdown trigger="click" @command="onIntervalChange">
              <button class="interval-btn num" title="自动刷新间隔">
                {{ store.refreshInterval > 0 ? store.refreshInterval + 's' : '暂停' }}
              </button>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item :command="10">每 10 秒刷新</el-dropdown-item>
                  <el-dropdown-item :command="15">每 15 秒刷新</el-dropdown-item>
                  <el-dropdown-item :command="30">每 30 秒刷新</el-dropdown-item>
                  <el-dropdown-item :command="60">每 60 秒刷新</el-dropdown-item>
                  <el-dropdown-item :command="0" divided>暂停自动刷新</el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
          </div>

          <!-- Alerts Popover -->
          <el-popover
            v-model:visible="alertsOpen"
            placement="bottom-end"
            :width="360"
            trigger="click"
            @show="onAlertsOpen"
          >
            <template #reference>
              <button class="icon-btn alert-btn" :title="unreadAlerts.length ? `有 ${unreadAlerts.length} 条未读告警` : '集群告警（已全部阅读）'">
                <Icon name="bell" :size="16" />
                <span v-if="unreadAlerts.length" class="alert-count num">
                  {{ unreadAlerts.length > 9 ? '9+' : unreadAlerts.length }}
                </span>
              </button>
            </template>
            <div class="alerts-box">
              <div class="alerts-head">
                <span>实时告警与硬件异常</span>
                <div class="alerts-head-ops">
                  <span class="num muted">{{ visibleAlerts.length }} 条</span>
                  <button
                    v-if="visibleAlerts.length"
                    type="button"
                    class="alerts-action"
                    @click="dismissAllAlerts"
                  >
                    全部忽略
                  </button>
                  <button
                    v-else-if="dismissedAlertCount > 0"
                    type="button"
                    class="alerts-action"
                    @click="restoreDismissedAlerts"
                  >
                    恢复已忽略 ({{ dismissedAlertCount }})
                  </button>
                </div>
              </div>
              <div v-if="!visibleAlerts.length" class="alerts-empty">
                <Icon name="check" :size="18" />
                <span>{{ dismissedAlertCount > 0 ? '当前告警均已忽略（新异常出现时会自动提醒）' : '全部节点硬件与运行状态正常' }}</span>
              </div>
              <div v-else class="alerts-list">
                <div
                  v-for="a in visibleAlerts"
                  :key="a.id"
                  class="alert-row"
                  :class="[a.level, { 'is-unread': openedUnreadKeys.has(a.seenKey || a.id) }]"
                  @click="openAlertHost(a)"
                >
                  <span class="alert-dot" />
                  <div class="alert-body">
                    <div class="alert-title">{{ a.title }}</div>
                    <div class="alert-detail">{{ a.detail }}</div>
                  </div>
                  <button
                    type="button"
                    class="alert-dismiss"
                    title="暂时忽略此条提醒"
                    @click.stop="dismissAlert(a)"
                  >
                    ×
                  </button>
                </div>
              </div>
              <div v-if="visibleAlerts.length && dismissedAlertCount > 0" class="alerts-foot">
                <button type="button" class="alerts-action" @click="restoreDismissedAlerts">
                  查看已忽略的 {{ dismissedAlertCount }} 条
                </button>
              </div>
            </div>
          </el-popover>

          <!-- Theme toggle -->
          <button
            class="icon-btn"
            :title="store.theme === 'dark' ? '切换明亮清新主题' : '切换夜间护眼模式'"
            @click="toggleTheme"
          >
            <Icon :name="store.theme === 'dark' ? 'sun' : 'moon'" :size="16" />
          </button>

          <!-- User menu -->
          <el-dropdown trigger="click" @command="onCommand">
            <button class="user-btn">
              <span class="avatar">{{ userInitial }}</span>
              <span class="user-name">{{ user?.username || '...' }}</span>
              <span v-if="isAdmin" class="role-tag">ADMIN</span>
            </button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="creds">我的 SSH 凭据</el-dropdown-item>
                <el-dropdown-item command="agent">Agent 接入与 PAT</el-dropdown-item>
                <el-dropdown-item command="pwd">修改登录密码</el-dropdown-item>
                <el-dropdown-item command="logout" divided>退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </header>

      <!-- Lab Announcements & Maintenance Banner -->
      <div v-if="visibleAnnouncements.length" class="ann-strip">
        <div
          v-for="ann in visibleAnnouncements"
          :key="ann.id"
          class="ann-item"
          :class="`lvl-${ann.level}`"
        >
          <Icon name="megaphone" :size="15" />
          <span class="ann-badge">
            {{ ann.level === 'maintenance' ? '维护通知' : ann.level === 'warning' ? '重要提醒' : '课题组公告' }}
          </span>
          <b class="ann-title">{{ ann.title }}</b>
          <span v-if="ann.content" class="ann-content">{{ ann.content }}</span>
          <span v-if="ann.target_host_names?.length" class="pill pill-muted mono">
            节点 {{ ann.target_host_names.join(', ') }}
          </span>
          <span v-if="ann.start_ts || ann.end_ts" class="ann-time num">
            {{ ann.start_ts ? fmtShortTime(ann.start_ts) : '现在' }} ~ {{ ann.end_ts ? fmtShortTime(ann.end_ts) : '长期' }}
          </span>
          <button class="ann-close" title="暂时收起" @click="dismissAnn(ann)">×</button>
        </div>
      </div>

      <main class="main-view" :class="{ 'full-bleed': route.name === 'terminal' }">
        <router-view />
      </main>
    </div>

    <!-- Global Ctrl+K Command Palette -->
    <CommandPalette />

    <!-- Change Password / Forced First-Login Password Reset Dialog -->
    <el-dialog
      v-model="pwdVisible"
      :title="mustChangePwd ? '首次登录 · 请先修改初始密码' : '修改登录密码'"
      width="430px"
      :close-on-click-modal="!mustChangePwd"
      :close-on-press-escape="!mustChangePwd"
      :show-close="!mustChangePwd"
    >
      <el-alert
        v-if="mustChangePwd"
        type="warning"
        show-icon
        :closable="false"
        title="管理员要求你在首次登录后立即修改初始密码，修改完成后即可正常访问全部功能。"
        style="margin-bottom: 14px"
      />
      <el-form label-width="86px">
        <el-form-item label="原密码">
          <el-input v-model="pwd.old" type="password" show-password />
        </el-form-item>
        <el-form-item label="新密码">
          <el-input v-model="pwd.new1" type="password" show-password placeholder="至少 8 位，建议含字母数字" />
        </el-form-item>
        <el-form-item label="确认新密码">
          <el-input v-model="pwd.new2" type="password" show-password @keyup.enter="changePassword" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button v-if="!mustChangePwd" @click="pwdVisible = false">取消</el-button>
        <el-button v-else @click="onCommand('logout')">退出登录</el-button>
        <el-button type="primary" :loading="pwdLoading" @click="changePassword">保存新密码</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { post, setToken } from '../api'
import { fmtShortTime, isGpuIdle } from '../format'
import {
  clusterAlerts,
  clusterStats,
  loadMe,
  logout,
  refreshAnnouncements,
  refreshHosts,
  saveRadarConfig,
  setRefreshInterval,
  store,
  toggleSidebar,
  toggleTheme,
} from '../store'
import CommandPalette from '../components/CommandPalette.vue'
import Icon from '../components/Icon.vue'

const SEEN_ALERTS_KEY = 'gpupanel.seenAlerts'
const DISMISSED_ALERTS_KEY = 'gpupanel.dismissedAlerts'
const DISMISSED_ANNS_KEY = 'gpupanel.dismissedAnns'

function loadKeySet(storageKey) {
  try {
    const arr = JSON.parse(localStorage.getItem(storageKey) || '[]')
    return new Set(Array.isArray(arr) ? arr : [])
  } catch {
    return new Set()
  }
}

function saveKeySet(storageKey, set) {
  try {
    localStorage.setItem(storageKey, JSON.stringify([...set].slice(-200)))
  } catch { /* ignore */ }
}

const route = useRoute()
const router = useRouter()
const mobileNavOpen = ref(false)
const alertsOpen = ref(false)
const dismissedAnns = ref(loadKeySet(DISMISSED_ANNS_KEY))
const seenAlerts = ref(loadKeySet(SEEN_ALERTS_KEY))
const dismissedAlerts = ref(loadKeySet(DISMISSED_ALERTS_KEY))
const openedUnreadKeys = ref(new Set())

const visibleAlerts = computed(() =>
  clusterAlerts.value.filter((a) => !dismissedAlerts.value.has(a.seenKey || a.id))
)

const dismissedAlertCount = computed(() =>
  clusterAlerts.value.length - visibleAlerts.value.length
)

const unreadAlerts = computed(() =>
  visibleAlerts.value.filter((a) => !seenAlerts.value.has(a.seenKey || a.id))
)

function onAlertsOpen() {
  openedUnreadKeys.value = new Set(unreadAlerts.value.map((a) => a.seenKey || a.id))
  if (unreadAlerts.value.length) {
    const next = new Set(seenAlerts.value)
    for (const a of visibleAlerts.value) next.add(a.seenKey || a.id)
    seenAlerts.value = next
    saveKeySet(SEEN_ALERTS_KEY, next)
  }
}

function dismissAlert(a) {
  const k = a.seenKey || a.id
  const nextD = new Set(dismissedAlerts.value)
  nextD.add(k)
  dismissedAlerts.value = nextD
  saveKeySet(DISMISSED_ALERTS_KEY, nextD)
  const nextS = new Set(seenAlerts.value)
  nextS.add(k)
  seenAlerts.value = nextS
  saveKeySet(SEEN_ALERTS_KEY, nextS)
}

function dismissAllAlerts() {
  const nextD = new Set(dismissedAlerts.value)
  const nextS = new Set(seenAlerts.value)
  for (const a of clusterAlerts.value) {
    const k = a.seenKey || a.id
    nextD.add(k)
    nextS.add(k)
  }
  dismissedAlerts.value = nextD
  seenAlerts.value = nextS
  saveKeySet(DISMISSED_ALERTS_KEY, nextD)
  saveKeySet(SEEN_ALERTS_KEY, nextS)
}

function restoreDismissedAlerts() {
  dismissedAlerts.value = new Set()
  saveKeySet(DISMISSED_ALERTS_KEY, dismissedAlerts.value)
}

function openAlertHost(a) {
  alertsOpen.value = false
  go(`/host/${a.hostId}`)
}

// 告警恢复消失后自动从已读/忽略集合清理，确保未来再次异常时能重新提醒
watch(
  () => [store.hostsUpdatedAt, clusterAlerts.value.map((a) => a.seenKey || a.id).join(',')],
  () => {
    if (!store.hostsUpdatedAt || !store.hosts.length) return
    const activeKeys = new Set(clusterAlerts.value.map((a) => a.seenKey || a.id))
    let changedS = false
    const nextS = new Set()
    for (const k of seenAlerts.value) {
      if (activeKeys.has(k)) nextS.add(k)
      else changedS = true
    }
    if (changedS) {
      seenAlerts.value = nextS
      saveKeySet(SEEN_ALERTS_KEY, nextS)
    }
    let changedD = false
    const nextD = new Set()
    for (const k of dismissedAlerts.value) {
      if (activeKeys.has(k)) nextD.add(k)
      else changedD = true
    }
    if (changedD) {
      dismissedAlerts.value = nextD
      saveKeySet(DISMISSED_ALERTS_KEY, nextD)
    }
  }
)

const user = computed(() => store.user)
const isAdmin = computed(() => !!store.user?.is_admin)
const mustChangePwd = computed(() => !!store.user?.must_change_password)
const userInitial = computed(() => (store.user?.username || '?').slice(0, 1).toUpperCase())
const missingCredCount = computed(() => store.hosts.filter((h) => !h.has_credential).length)
const badHealthCount = computed(() => store.hosts.filter((h) => (h.health_score ?? 100) < 80).length)

const visibleAnnouncements = computed(() =>
  store.announcements.filter((a) => !dismissedAnns.value.has(`${a.id}:${a.updated_at}`))
)

function dismissAnn(ann) {
  const next = new Set([...dismissedAnns.value, `${ann.id}:${ann.updated_at}`])
  dismissedAnns.value = next
  saveKeySet(DISMISSED_ANNS_KEY, next)
}

const navGroups = computed(() => {
  const g1 = {
    label: '监控与调度',
    items: [
      {
        path: '/',
        label: '集群总览',
        icon: 'grid',
        badge: clusterStats.value.totalGpus ? `${clusterStats.value.idleGpus}空` : '',
        badgeClass: clusterStats.value.idleGpus > 0 ? 'badge-idle' : '',
      },
      { path: '/calendar', label: '显卡日历', icon: 'calendar', badge: '', badgeClass: '' },
      {
        path: '/processes',
        label: '任务与算力',
        icon: 'activity',
        badge: clusterStats.value.totalProcs ? String(clusterStats.value.totalProcs) : '',
        badgeClass: clusterStats.value.myProcs > 0 ? 'badge-primary' : '',
      },
      { path: '/compare', label: '自由对比', icon: 'compare', badge: '', badgeClass: '' },
    ],
  }
  const g2 = {
    label: '体检与工具',
    items: [
      {
        path: '/health',
        label: '硬件体检',
        icon: 'heart',
        badge: badHealthCount.value ? `${badHealthCount.value}异常` : '',
        badgeClass: 'badge-hot',
      },
      { path: '/storage', label: '磁盘治理', icon: 'disk', badge: '', badgeClass: '' },
      { path: '/agent', label: 'Agent 接入', icon: 'bot', badge: 'MCP', badgeClass: 'badge-primary' },
    ],
  }
  const g3 = {
    label: '个人与管理',
    items: [
      {
        path: '/credentials',
        label: '我的凭据',
        icon: 'key',
        badge: missingCredCount.value > 0 ? `${missingCredCount.value}待配` : '',
        badgeClass: 'badge-warn',
      },
    ],
  }
  if (isAdmin.value) {
    g3.items.push({ path: '/admin', label: '系统管理', icon: 'shield', badge: '', badgeClass: '' })
  }
  return [g1, g2, g3]
})

const activeHostId = computed(() => {
  const id = Number(route.params.id)
  return Number.isFinite(id) && id > 0 ? id : null
})

const currentHost = computed(() =>
  activeHostId.value ? store.hosts.find((h) => h.id === activeHostId.value) : null
)
const pageTitle = computed(() => route.meta?.title || 'GPU 集群看板')
const updatedTitle = computed(() =>
  store.hostsUpdatedAt ? `上次更新 ${new Date(store.hostsUpdatedAt).toLocaleTimeString()}，点击立即刷新` : '立即刷新'
)

function isNavActive(path) {
  if (path === '/') return route.path === '/'
  return route.path.startsWith(path)
}

function go(path) {
  mobileNavOpen.value = false
  router.push(path)
}

function nodeFreeLabel(h) {
  if (h.status === 'offline') return '离线'
  if (h.status === 'error') return '异常'
  const gpus = h.snapshot?.gpus || []
  if (!gpus.length) return '—'
  const idle = gpus.filter((g) => isGpuIdle(g)).length
  return `${idle}/${gpus.length} 空`
}

function nodeFreeClass(h) {
  if (h.status === 'offline') return 'is-off'
  if (h.status === 'error') return 'is-hot'
  const gpus = h.snapshot?.gpus || []
  const idle = gpus.filter((g) => isGpuIdle(g)).length
  return idle > 0 ? 'is-idle' : 'is-busy'
}

function hostVramPct(h) {
  const gpus = h.snapshot?.gpus || []
  const total = gpus.reduce((s, g) => s + (g.mem_total || 0), 0)
  const used = gpus.reduce((s, g) => s + (g.mem_used || 0), 0)
  return total > 0 ? Math.min(100, Math.round((100 * used) / total)) : 0
}

function hostBarColor(h) {
  if (h.status !== 'online') return 'var(--text-faint)'
  const p = hostVramPct(h)
  if (p >= 85) return 'var(--accent-hot)'
  if (p >= 50) return 'var(--accent-load)'
  return 'var(--accent-primary)'
}

function nodeTooltip(h) {
  return `${h.name} (${h.ip}) · ${nodeFreeLabel(h)}${h.note ? ' · ' + h.note : ''}`
}

let timer = null
function restartTimer() {
  if (timer) {
    clearInterval(timer)
    timer = null
  }
  if (store.refreshInterval > 0) {
    timer = setInterval(() => {
      if (!mustChangePwd.value) {
        refreshHosts(true).catch(() => {})
        refreshAnnouncements()
      }
    }, store.refreshInterval * 1000)
  }
}

function onIntervalChange(sec) {
  setRefreshInterval(sec)
  restartTimer()
  ElMessage.success(sec > 0 ? `已设为每 ${sec} 秒自动刷新` : '已暂停自动刷新')
}

async function manualRefresh() {
  try {
    await Promise.all([refreshHosts(false), refreshAnnouncements()])
  } catch (e) {
    ElMessage.error(e.message)
  }
}

function onGlobalKeydown(e) {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault()
    if (!mustChangePwd.value) {
      store.cmdPaletteOpen = !store.cmdPaletteOpen
    }
  }
}

const pwdVisible = ref(false)
const pwdLoading = ref(false)
const pwd = reactive({ old: '', new1: '', new2: '' })

watch(mustChangePwd, (v) => {
  if (v) pwdVisible.value = true
}, { immediate: true })

onMounted(async () => {
  window.addEventListener('keydown', onGlobalKeydown)
  try {
    await loadMe(true)
    if (mustChangePwd.value) {
      pwdVisible.value = true
    } else {
      await Promise.all([refreshHosts(false), refreshAnnouncements()])
    }
  } catch { /* 401 handled */ }
  restartTimer()
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onGlobalKeydown)
  if (timer) clearInterval(timer)
})

watch(() => route.path, () => { mobileNavOpen.value = false })

function onCommand(cmd) {
  if (cmd === 'creds') go('/credentials')
  else if (cmd === 'agent') go('/agent')
  else if (cmd === 'pwd') {
    pwd.old = pwd.new1 = pwd.new2 = ''
    pwdVisible.value = true
  } else if (cmd === 'logout') {
    setToken('')
    logout()
    router.replace('/login')
  }
}

async function changePassword() {
  if (pwd.new1.length < 8) {
    ElMessage.warning('新密码至少 8 位')
    return
  }
  if (pwd.new1 !== pwd.new2) {
    ElMessage.warning('两次输入的新密码不一致')
    return
  }
  if (pwd.new1 === pwd.old) {
    ElMessage.warning('新密码不能与原密码相同')
    return
  }
  pwdLoading.value = true
  try {
    await post('/api/auth/password', { old_password: pwd.old, new_password: pwd.new1 })
    ElMessage.success('密码已修改')
    const wasForced = mustChangePwd.value
    if (store.user) store.user.must_change_password = false
    pwdVisible.value = false
    if (wasForced) {
      await Promise.all([refreshHosts(false), refreshAnnouncements()])
    }
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    pwdLoading.value = false
  }
}
</script>

<style scoped>
.shell {
  min-height: 100%;
  display: flex;
  background: transparent;
}

.rail {
  width: 238px;
  flex-shrink: 0;
  background: var(--bg-rail);
  border-right: 1px solid var(--border-subtle);
  display: flex;
  flex-direction: column;
  position: sticky;
  top: 0;
  height: 100vh;
  z-index: 30;
  transition: width 180ms ease;
}

.shell.collapsed .rail { width: 68px; }

.rail-brand {
  height: 56px;
  padding: 0 16px;
  display: flex;
  align-items: center;
  gap: 11px;
  border-bottom: 1px solid var(--border-subtle);
  cursor: pointer;
  user-select: none;
}

.shell.collapsed .rail-brand { justify-content: center; padding: 0; }

.brand-mark {
  width: 34px;
  height: 34px;
  border-radius: 10px;
  background: linear-gradient(135deg, var(--accent-primary-soft), var(--accent-idle-soft));
  border: 1px solid var(--border-accent);
  color: var(--accent-primary);
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.brand-name {
  font-family: var(--font-display);
  font-size: 16px;
  font-weight: 700;
  letter-spacing: 0.06em;
  line-height: 1.1;
}

.brand-sub {
  font-family: var(--font-mono);
  font-size: 9.5px;
  letter-spacing: 0.12em;
  color: var(--text-muted);
  margin-top: 2px;
}

.rail-scroll {
  flex: 1;
  overflow-y: auto;
  padding: 10px 10px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.rail-section {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 8px 3px;
}

.section-label {
  font-size: 10.5px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.07em;
  color: var(--text-muted);
  padding: 0 8px 3px;
}

.section-head .section-label { padding: 0; }
.section-count { font-size: 11px; color: var(--text-muted); }

.nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 8px 10px;
  border: 1px solid transparent;
  border-radius: 9px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  text-align: left;
}

.shell.collapsed .nav-item { justify-content: center; padding: 9px 0; }
.nav-item:hover { background: var(--bg-hover); color: var(--text-primary); }
.nav-item.active {
  background: var(--accent-primary-soft);
  border-color: var(--border-accent);
  color: var(--accent-primary);
  font-weight: 600;
}

.nav-label { flex: 1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

.nav-badge {
  font-size: 10px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 999px;
  background: var(--bg-elevated);
  color: var(--text-secondary);
}

.nav-badge.badge-idle { background: var(--accent-idle-soft); color: var(--accent-idle); }
.nav-badge.badge-primary { background: var(--accent-primary-soft); color: var(--accent-primary); }
.nav-badge.badge-warn { background: var(--accent-load-soft); color: var(--accent-load); }
.nav-badge.badge-hot { background: var(--accent-hot-soft); color: var(--accent-hot); }

.node-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 9px;
  border-radius: 9px;
  border: 1px solid transparent;
  cursor: pointer;
}

.shell.collapsed .node-row { flex-direction: column; gap: 4px; padding: 7px 4px; }
.node-row:hover { background: var(--bg-hover); }
.node-row.active { background: var(--bg-elevated); border-color: var(--border-strong); }

.node-main { flex: 1; min-width: 0; }
.node-top { display: flex; align-items: center; justify-content: space-between; gap: 5px; margin-bottom: 4px; }
.node-name { font-size: 12.5px; font-weight: 600; display: inline-flex; align-items: center; gap: 4px; }
.maint-tag { font-size: 9.5px; padding: 0 4px; border-radius: 4px; background: var(--accent-violet-soft); color: var(--accent-violet); }
.node-free { font-size: 11px; font-weight: 600; flex-shrink: 0; }
.node-free.is-idle { color: var(--accent-idle); }
.node-free.is-busy { color: var(--accent-load); }
.node-free.is-hot { color: var(--accent-hot); }
.node-free.is-off { color: var(--text-faint); }

.node-bar { height: 3px; border-radius: 99px; background: var(--bg-inset); overflow: hidden; }
.node-bar-fill { height: 100%; border-radius: 99px; transition: width 240ms ease; }

.node-quick { display: flex; gap: 2px; opacity: 0; transition: opacity 140ms ease; }
.node-row:hover .node-quick, .node-row.active .node-quick { opacity: 1; }

.mini-btn {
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
.mini-btn:hover { background: var(--bg-surface); border-color: var(--border-subtle); color: var(--accent-primary); }
.node-short { font-size: 10.5px; color: var(--text-secondary); }

.rail-foot { padding: 10px; border-top: 1px solid var(--border-subtle); }
.collapse-btn {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 7px 10px;
  border-radius: 8px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-secondary);
  font-size: 12px;
  cursor: pointer;
}

.content-col { flex: 1; min-width: 0; display: flex; flex-direction: column; }

.topbar {
  height: 56px;
  padding: 0 22px;
  background: var(--bg-rail);
  backdrop-filter: blur(8px);
  border-bottom: 1px solid var(--border-subtle);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  position: sticky;
  top: 0;
  z-index: 20;
}

.topbar-left, .topbar-right { display: flex; align-items: center; gap: 9px; min-width: 0; }
.crumb { display: flex; align-items: center; gap: 10px; min-width: 0; }
.crumb-title { font-size: 15px; font-weight: 700; white-space: nowrap; }
.crumb-meta {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 3px 10px;
  border-radius: 999px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  color: var(--text-secondary);
  font-size: 12px;
  white-space: nowrap;
}

.cmd-trigger {
  height: 33px;
  padding: 0 10px;
  border-radius: 9px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-muted);
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  cursor: pointer;
}
.cmd-trigger:hover { border-color: var(--border-accent); color: var(--text-primary); }
.cmd-trigger kbd {
  font-size: 10px;
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
}

.radar-on {
  color: var(--accent-idle) !important;
  border-color: rgba(16, 185, 129, 0.45) !important;
  background: var(--accent-idle-soft) !important;
}

.radar-box { display: flex; flex-direction: column; gap: 10px; font-size: 12.5px; }
.rb-head { display: flex; justify-content: space-between; align-items: center; }
.rb-desc { margin: 0; font-size: 11.5px; color: var(--text-muted); line-height: 1.5; }
.rb-row { display: flex; justify-content: space-between; align-items: center; gap: 8px; }

.refresh-group {
  display: inline-flex;
  align-items: center;
  border: 1px solid var(--border-subtle);
  border-radius: 8px;
  background: var(--bg-surface);
  overflow: hidden;
}
.refresh-group .icon-btn { border: none; border-radius: 0; height: 32px; width: 32px; }
.interval-btn {
  height: 32px;
  padding: 0 8px;
  border: none;
  border-left: 1px solid var(--border-subtle);
  background: transparent;
  color: var(--text-secondary);
  font-size: 11.5px;
  cursor: pointer;
}

.icon-btn {
  width: 33px;
  height: 33px;
  border-radius: 8px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-secondary);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  position: relative;
}
.icon-btn:hover { color: var(--text-primary); border-color: var(--border-strong); background: var(--bg-hover); }
.spinning svg { animation: spin 0.9s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }

.alert-count {
  position: absolute;
  top: -4px;
  right: -4px;
  min-width: 16px;
  height: 16px;
  padding: 0 4px;
  border-radius: 99px;
  background: var(--accent-hot);
  color: #fff;
  font-size: 10px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
}

.user-btn {
  height: 33px;
  padding: 0 10px 0 5px;
  border-radius: 999px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-primary);
  display: inline-flex;
  align-items: center;
  gap: 7px;
  cursor: pointer;
  font-size: 13px;
}

.avatar {
  width: 23px;
  height: 23px;
  border-radius: 50%;
  background: var(--accent-primary-soft);
  color: var(--accent-primary);
  font-family: var(--font-display);
  font-size: 12px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}

.role-tag {
  font-family: var(--font-mono);
  font-size: 9.5px;
  font-weight: 700;
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--accent-load-soft);
  color: var(--accent-load);
}

/* Announcements Banner */
.ann-strip {
  padding: 8px 22px 0;
  max-width: 1680px;
  width: 100%;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.ann-item {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 8px 14px;
  border-radius: 11px;
  font-size: 12.5px;
  flex-wrap: wrap;
}

.ann-item.lvl-info { background: var(--accent-primary-soft); border: 1px solid var(--border-accent); color: var(--text-primary); }
.ann-item.lvl-warning { background: var(--accent-load-soft); border: 1px solid rgba(245, 158, 11, 0.35); color: var(--text-primary); }
.ann-item.lvl-maintenance { background: var(--accent-violet-soft); border: 1px solid rgba(139, 92, 246, 0.35); color: var(--text-primary); }

.ann-badge {
  font-size: 11px;
  font-weight: 700;
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--bg-surface);
}
.ann-content { color: var(--text-secondary); }
.ann-time { margin-left: auto; font-size: 11.5px; color: var(--text-muted); }
.ann-close { border: none; background: transparent; color: var(--text-muted); font-size: 16px; cursor: pointer; }

.alerts-box { display: flex; flex-direction: column; gap: 10px; }
.alerts-head { display: flex; justify-content: space-between; align-items: center; font-weight: 600; font-size: 13px; padding-bottom: 8px; border-bottom: 1px solid var(--border-subtle); }
.alerts-head-ops { display: inline-flex; align-items: center; gap: 10px; }
.alerts-action { border: none; background: transparent; color: var(--accent-primary); font-size: 11.5px; font-weight: 600; cursor: pointer; padding: 0; }
.alerts-action:hover { text-decoration: underline; }
.alerts-foot { padding-top: 8px; border-top: 1px dashed var(--border-subtle); text-align: right; }
.alerts-empty { display: flex; align-items: center; gap: 8px; padding: 14px 6px; color: var(--accent-idle); font-size: 12.5px; }
.alerts-list { display: flex; flex-direction: column; gap: 6px; max-height: 320px; overflow-y: auto; }
.alert-row { display: flex; align-items: flex-start; gap: 9px; padding: 8px 10px; border-radius: 9px; border: 1px solid var(--border-subtle); background: var(--bg-elevated); text-align: left; cursor: pointer; width: 100%; }
.alert-row:hover { border-color: var(--border-strong); background: var(--bg-hover); }
.alert-row.is-unread { background: color-mix(in srgb, var(--accent-primary-soft) 45%, var(--bg-elevated)); }
.alert-body { flex: 1; min-width: 0; }
.alert-dot { width: 7px; height: 7px; border-radius: 50%; margin-top: 5px; flex-shrink: 0; }
.alert-row.danger .alert-dot { background: var(--accent-hot); }
.alert-row.warning .alert-dot { background: var(--accent-load); }
.alert-title { font-size: 12.5px; font-weight: 600; color: var(--text-primary); }
.alert-detail { font-size: 11.5px; color: var(--text-muted); margin-top: 2px; }
.alert-dismiss { border: none; background: transparent; color: var(--text-faint); font-size: 15px; line-height: 1; width: 22px; height: 22px; border-radius: 6px; cursor: pointer; flex-shrink: 0; }
.alert-dismiss:hover { background: var(--bg-surface); color: var(--text-primary); }

.main-view { flex: 1; padding: 18px 24px 36px; max-width: 1680px; width: 100%; margin: 0 auto; }
.main-view.full-bleed { max-width: none; padding: 12px 18px 16px; }

.mobile-only, .mobile-mask { display: none; }
.muted { color: var(--text-muted); }

@media (max-width: 960px) {
  .mobile-only { display: inline-flex; }
  .mobile-mask { display: block; position: fixed; inset: 0; background: rgba(15, 23, 42, 0.4); z-index: 25; }
  .rail { position: fixed; left: 0; top: 0; transform: translateX(-100%); transition: transform 200ms ease; width: 256px !important; }
  .rail.mobile-open { transform: translateX(0); }
  .topbar { padding: 0 14px; }
  .main-view { padding: 14px 14px 28px; }
  .cmd-trigger span, .cmd-trigger kbd, .crumb-meta { display: none; }
}
</style>
