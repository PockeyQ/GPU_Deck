import { computed, reactive } from 'vue'
import { ElNotification } from 'element-plus'
import { get } from './api'
import { gpuFreeBytes, isGpuIdle, shortGpuName } from './format'

const THEME_KEY = 'gp_theme_v2'
const COLLAPSE_KEY = 'gp_sidebar_collapsed'
const INTERVAL_KEY = 'gp_refresh_interval'
const RADAR_KEY = 'gp_idle_radar'

function loadRadar() {
  try {
    return JSON.parse(localStorage.getItem(RADAR_KEY) || '{}')
  } catch {
    return {}
  }
}

const savedRadar = loadRadar()

export const store = reactive({
  user: null,
  loaded: false,
  theme: localStorage.getItem(THEME_KEY) || 'light',
  sidebarCollapsed: localStorage.getItem(COLLAPSE_KEY) === '1',
  refreshInterval: Number(localStorage.getItem(INTERVAL_KEY) || 15),
  hosts: [],
  hostsLoading: false,
  hostsError: '',
  hostsUpdatedAt: null,
  announcements: [],
  maintenanceHostIds: [],
  cmdPaletteOpen: false,
  radar: {
    enabled: !!savedRadar.enabled,
    minVramGb: Number(savedRadar.minVramGb || 20),
    model: savedRadar.model || '',
  },
})

let lastIdleKeys = new Set()

export function saveRadarConfig() {
  localStorage.setItem(RADAR_KEY, JSON.stringify(store.radar))
  if (store.radar.enabled && typeof Notification !== 'undefined' && Notification.permission === 'default') {
    Notification.requestPermission().catch(() => {})
  }
}

function checkRadar(hosts) {
  const curIdle = new Map()
  const mq = (store.radar.model || '').trim().toLowerCase()
  for (const h of hosts) {
    if (h.status !== 'online' || h.in_maintenance) continue
    for (const g of h.snapshot?.gpus || []) {
      if (!isGpuIdle(g)) continue
      const freeGb = gpuFreeBytes(g) / (1024 ** 3)
      if (freeGb < store.radar.minVramGb) continue
      if (mq && !(g.name || '').toLowerCase().includes(mq)) continue
      curIdle.set(`${h.id}:${g.index}`, {
        host: h.name,
        gpu: g.index,
        model: shortGpuName(g.name),
        freeGb: freeGb.toFixed(1),
      })
    }
  }
  if (store.radar.enabled && lastIdleKeys.size > 0) {
    const newlyFree = []
    for (const [k, info] of curIdle.entries()) {
      if (!lastIdleKeys.has(k)) newlyFree.push(info)
    }
    if (newlyFree.length) {
      const msg = newlyFree
        .slice(0, 3)
        .map((x) => `${x.host} GPU ${x.gpu} (${x.model}, 余 ${x.freeGb}G)`)
        .join('；')
      ElNotification({
        title: '抢卡雷达：发现新空闲显卡！',
        message: msg,
        type: 'success',
        duration: 8000,
      })
      if (typeof Notification !== 'undefined' && Notification.permission === 'granted') {
        try {
          new Notification('GPU Deck 空卡提醒', { body: msg })
        } catch { /* ignore */ }
      }
    }
  }
  lastIdleKeys = new Set(curIdle.keys())
}

export function applyTheme(theme) {
  store.theme = theme === 'dark' ? 'dark' : 'light'
  localStorage.setItem(THEME_KEY, store.theme)
  document.documentElement.classList.toggle('dark', store.theme === 'dark')
}

export function initTheme() {
  applyTheme(store.theme)
}

export function toggleTheme() {
  applyTheme(store.theme === 'dark' ? 'light' : 'dark')
}

export function toggleSidebar() {
  store.sidebarCollapsed = !store.sidebarCollapsed
  localStorage.setItem(COLLAPSE_KEY, store.sidebarCollapsed ? '1' : '0')
}

export function setRefreshInterval(sec) {
  store.refreshInterval = Number(sec)
  localStorage.setItem(INTERVAL_KEY, String(store.refreshInterval))
}

export async function loadMe(force = false) {
  if (store.loaded && !force) return store.user
  store.user = await get('/api/auth/me')
  store.loaded = true
  return store.user
}

export async function refreshAnnouncements() {
  try {
    const r = await get('/api/announcements')
    store.announcements = r.items || []
    store.maintenanceHostIds = r.maintenance_host_ids || []
  } catch { /* ignore */ }
}

export async function refreshHosts(silent = false) {
  if (store.user?.must_change_password) return []
  if (!silent) store.hostsLoading = true
  try {
    store.hosts = await get('/api/hosts')
    store.hostsError = ''
    store.hostsUpdatedAt = Date.now()
    checkRadar(store.hosts)
    return store.hosts
  } catch (e) {
    if (!silent) store.hostsError = e.message
    throw e
  } finally {
    store.hostsLoading = false
  }
}

export function logout() {
  store.user = null
  store.loaded = false
  store.hosts = []
  store.announcements = []
  store.maintenanceHostIds = []
  store.hostsUpdatedAt = null
  lastIdleKeys = new Set()
}

/** 集群全局统计指标 */
export const clusterStats = computed(() => {
  let online = 0
  let totalGpus = 0
  let idleGpus = 0
  let myGpus = 0
  let vramUsed = 0
  let vramTotal = 0
  let powerDraw = 0
  let powerLimit = 0
  let utilSum = 0
  let utilCnt = 0
  let maxTemp = null
  let totalProcs = 0
  let myProcs = 0

  for (const h of store.hosts) {
    if (h.status === 'online') online += 1
    const snap = h.snapshot
    if (!snap) continue
    const procs = snap.gpu_procs || []
    totalProcs += procs.length
    myProcs += procs.filter((p) => p.is_mine).length
    const myGpuIdx = new Set(procs.filter((p) => p.is_mine).map((p) => p.gpu_index))
    myGpus += myGpuIdx.size

    for (const g of snap.gpus || []) {
      totalGpus += 1
      if (h.status === 'online' && !h.in_maintenance && isGpuIdle(g)) idleGpus += 1
      vramUsed += g.mem_used || 0
      vramTotal += g.mem_total || 0
      if (g.power != null) powerDraw += g.power
      if (g.power_limit != null) powerLimit += g.power_limit
      if (g.util != null) {
        utilSum += g.util
        utilCnt += 1
      }
      if (g.temp != null) {
        maxTemp = maxTemp === null ? g.temp : Math.max(maxTemp, g.temp)
      }
    }
  }

  return {
    totalHosts: store.hosts.length,
    onlineHosts: online,
    totalGpus,
    idleGpus,
    myGpus,
    vramUsed,
    vramTotal,
    vramPct: vramTotal > 0 ? (100 * vramUsed) / vramTotal : 0,
    powerDraw: Math.round(powerDraw),
    powerLimit: Math.round(powerLimit),
    avgUtil: utilCnt > 0 ? utilSum / utilCnt : 0,
    maxTemp: maxTemp !== null ? Math.round(maxTemp) : null,
    totalProcs,
    myProcs,
  }
})

/** 实时集群异常告警列表（含硬件掉卡/ECC/Xid 体检异常） */
export const clusterAlerts = computed(() => {
  const list = []
  for (const h of store.hosts) {
    for (const iss of h.health_issues || []) {
      const stableMsg = String(iss.msg || '').replace(/\d+(?:\.\d+)?/g, '#')
      list.push({
        id: `hi-${h.id}-${iss.part}-${iss.msg}`,
        seenKey: `hi-${h.id}-${iss.part}-${stableMsg}`,
        level: iss.level === 'danger' ? 'danger' : 'warning',
        hostId: h.id,
        hostName: h.name,
        title: `${h.name} · ${iss.msg}`,
        detail: h.note || `${h.ip}:${h.ssh_port}`,
      })
    }
    const snap = h.snapshot
    if (snap?.clock_skew) {
      list.push({
        id: `skew-${h.id}`,
        seenKey: `skew-${h.id}`,
        level: 'warning',
        hostId: h.id,
        hostName: h.name,
        title: `${h.name} 时钟偏差 ${Math.round(snap.clock_skew)}s`,
        detail: '建议检查服务器 NTP 同步状态',
      })
    }
  }
  return list
})
