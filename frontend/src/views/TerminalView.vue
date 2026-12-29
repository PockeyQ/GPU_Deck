<template>
  <div class="term-deck" :class="{ fullscreen: isFullscreen }">
    <!-- Multi-Tab Bar -->
    <div class="tab-bar">
      <div class="tabs-scroll">
        <div
          v-for="t in tabs"
          :key="t.key"
          class="t-tab"
          :class="{ active: activeKey === t.key }"
          @click="selectTab(t.key)"
        >
          <span class="beacon" :class="tabDot(t.status)" />
          <span class="t-label">{{ t.label }}</span>
          <span v-if="t.status === 'connected'" class="t-dur num">{{ fmtElapsed(t.connectedAt) }}</span>
          <button
            v-if="tabs.length > 1"
            class="t-close"
            title="关闭会话"
            @click.stop="closeTab(t.key)"
          >
            ×
          </button>
        </div>

        <el-dropdown trigger="click" @command="openHostTab">
          <button class="add-tab" title="新建终端标签">
            <Icon name="plus" :size="14" />
            <span>新建会话</span>
          </button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item
                v-for="h in store.hosts"
                :key="h.id"
                :command="h.id"
              >
                <span class="beacon" :class="h.status" style="margin-right: 8px" />
                {{ h.name }} ({{ h.ip }}:{{ h.ssh_port }})
              </el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>

      <div class="term-tools">
        <button
          class="tool-btn"
          :class="{ 'tool-active': tmuxDrawerOpen }"
          title="展开/收起 tmux 会话工作台"
          @click="toggleTmuxDrawer"
        >
          tmux ({{ tmuxSessions.length }})
        </button>
        <button class="tool-btn" title="生成 SSH 端口转发命令 (TensorBoard / Jupyter)" @click="fwdDialog = true">
          端口转发
        </button>
        <button class="tool-btn" title="缩小字体" @click="changeFont(-1)">A-</button>
        <span class="font-read num">{{ fontSize }}px</span>
        <button class="tool-btn" title="放大字体" @click="changeFont(1)">A+</button>

        <el-select v-model="termTheme" size="small" style="width: 108px" @change="applyAllThemes">
          <el-option label="深海黑曜" value="obsidian" />
          <el-option label="午夜蓝 slate" value="midnight" />
          <el-option label="极简浅色" value="paper" />
        </el-select>

        <button class="tool-btn" title="重新连接当前终端" @click="reconnectActive">
          <Icon name="refresh" :size="14" />
        </button>
        <button class="tool-btn" title="切换全屏" @click="isFullscreen = !isFullscreen">
          <Icon name="maximize" :size="14" />
        </button>
        <button
          v-if="activeTab"
          class="tool-btn"
          title="打开本机文件管理"
          @click="$router.push(`/host/${activeTab.hostId}/files`)"
        >
          <Icon name="folder" :size="14" />
        </button>
      </div>
    </div>

    <!-- Quick Snippets & tmux Control Keys Bar -->
    <div class="snippet-bar">
      <span class="sb-label">科研指令</span>
      <button
        v-for="s in allSnippets"
        :key="s.label"
        class="snip-btn mono"
        :title="s.cmd"
        @click="sendSnippet(s.cmd)"
      >
        {{ s.label }}
      </button>
      <button class="snip-add" @click="snippetDialog = true">+ 自定义</button>
      <span class="sb-sep">|</span>
      <span class="sb-label">tmux 快捷键</span>
      <button
        v-for="tk in TMUX_KEYS"
        :key="tk.label"
        class="snip-btn tmux-key"
        :title="tk.tip"
        @click="sendSnippet(tk.seq)"
      >
        {{ tk.label }}
      </button>
      <div class="spacer" />
      <span v-if="activeHost" class="sb-info mono">
        {{ activeHost.ssh_user ? activeHost.ssh_user + '@' : '' }}{{ activeHost.ip }}:{{ activeHost.ssh_port }}
      </span>
    </div>

    <el-alert
      v-if="activeTab?.error"
      type="error"
      :title="activeTab.error"
      :closable="false"
      show-icon
      style="margin-bottom: 4px"
    />

    <!-- Stage + Collapsible tmux Workbench Drawer -->
    <div class="term-body">
      <div class="term-stage" :style="{ background: THEMES[termTheme].background }">
        <div
          v-for="t in tabs"
          :key="t.key"
          v-show="activeKey === t.key"
          :ref="(el) => setWrapRef(t.key, el)"
          class="term-pane"
        />
      </div>

      <aside v-if="tmuxDrawerOpen" class="panel tmux-side">
        <div class="ts-head">
          <b>tmux 会话 · {{ activeHost?.name || '' }}</b>
          <div class="ts-ops">
            <el-button size="small" type="primary" plain @click="openNewTmux">新建</el-button>
            <el-button size="small" :loading="tmuxLoading" @click="loadTmux">刷新</el-button>
          </div>
        </div>
        <div v-if="!tmuxAvail" class="muted small" style="padding: 12px">本机未安装 tmux</div>
        <div v-else-if="!tmuxSessions.length" class="muted small" style="padding: 12px">
          暂无活跃 tmux 会话，点「新建」一键带空闲卡启动训练。
        </div>
        <div v-else class="ts-list">
          <div v-for="s in tmuxSessions" :key="s.name" class="ts-item">
            <div class="ts-top">
              <b class="mono">{{ s.name }}</b>
              <span class="pill" :class="s.attached ? 'pill-idle' : 'pill-muted'">
                {{ s.windows }}窗 · {{ s.attached ? '已接入' : '后台' }}
              </span>
            </div>
            <div class="ts-btns">
              <button class="ts-btn primary" @click="attachTmux(s.name)">接入</button>
              <button class="ts-btn" @click="captureTmux(s.name)">预览输出</button>
              <button class="ts-btn danger" @click="killTmux(s.name)">关闭</button>
            </div>
          </div>
        </div>
      </aside>
    </div>

    <!-- New tmux Session Wizard -->
    <el-dialog v-model="newTmuxVisible" title="新建 tmux 训练会话" width="500px">
      <el-form label-width="92px">
        <el-form-item label="会话名">
          <el-input v-model="tmuxForm.session_name" placeholder="字母数字_-，如 grpo_exp1" />
        </el-form-item>
        <el-form-item label="工作目录">
          <el-input v-model="tmuxForm.cwd" placeholder="可选，如 ~/my-project" />
        </el-form-item>
        <el-form-item label="绑定显卡">
          <el-checkbox-group v-model="tmuxForm.gpu_indices">
            <el-checkbox v-for="g in activeHost?.snapshot?.gpus || []" :key="g.index" :value="g.index">
              GPU {{ g.index }}
            </el-checkbox>
          </el-checkbox-group>
        </el-form-item>
        <el-form-item label="启动命令">
          <el-input v-model="tmuxForm.command" type="textarea" :rows="3" class="mono" placeholder="可选，留空只开空壳 bash；如 python train.py 2>&1 | tee train.log" />
        </el-form-item>
        <el-form-item label="联动日历">
          <el-checkbox v-model="tmuxForm.reserve">同时在显卡日历上贴上预约标签</el-checkbox>
        </el-form-item>
        <template v-if="tmuxForm.reserve">
          <el-form-item label="预约用途"><el-input v-model="tmuxForm.reserve_title" placeholder="例如：GRPO 消融训练" /></el-form-item>
          <el-form-item label="预计时长"><el-input-number v-model="tmuxForm.reserve_hours" :min="0.5" :max="168" /> <span class="muted small" style="margin-left: 6px">小时</span></el-form-item>
        </template>
      </el-form>
      <template #footer>
        <el-button @click="newTmuxVisible = false">取消</el-button>
        <el-button type="primary" :loading="creatingTmux" @click="createTmux">创建并后台运行</el-button>
      </template>
    </el-dialog>

    <!-- tmux Capture Preview Dialog -->
    <el-dialog v-model="capVisible" :title="`tmux 屏幕预览：${capSession}`" width="72%">
      <pre class="cap-pre mono">{{ capContent }}</pre>
      <template #footer>
        <el-button @click="captureTmux(capSession)">刷新快照</el-button>
        <el-button type="primary" @click="attachTmux(capSession); capVisible = false">直接接入终端</el-button>
      </template>
    </el-dialog>

    <!-- SSH Port Forward Helper Dialog -->
    <el-dialog v-model="fwdDialog" title="一键生成本地 SSH 端口转发命令" width="520px">
      <div class="fwd-list">
        <div v-for="p in FWD_PRESETS" :key="p.port" class="fwd-row">
          <div>
            <b>{{ p.name }}</b> <span class="muted small">({{ p.port }})</span>
            <div class="mono tiny muted">{{ fwdCmd(p.port) }}</div>
          </div>
          <el-button size="small" type="primary" plain @click="copyFwd(p.port)">复制</el-button>
        </div>
      </div>
    </el-dialog>

    <!-- Custom Snippets Dialog -->
    <el-dialog v-model="snippetDialog" title="自定义快捷指令" width="480px">
      <div class="snip-form">
        <el-input v-model="newSnip.label" placeholder="名称，如：查看显存" style="width: 150px" />
        <el-input v-model="newSnip.cmd" placeholder="命令，如：nvidia-smi" class="mono" style="flex: 1" />
        <el-button type="primary" @click="addSnippet">添加</el-button>
      </div>
      <div v-if="customSnippets.length" class="snip-list">
        <div v-for="(s, idx) in customSnippets" :key="idx" class="snip-item">
          <div>
            <b>{{ s.label }}</b>
            <span class="mono muted" style="margin-left: 8px">{{ s.cmd }}</span>
          </div>
          <el-button link type="danger" size="small" @click="removeSnippet(idx)">删除</el-button>
        </div>
      </div>
      <div v-else class="muted" style="padding: 12px 0; font-size: 12.5px">
        还没有自定义指令；添加后保存在浏览器本地。
      </div>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Terminal } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import '@xterm/xterm/css/xterm.css'
import { get, getToken, post } from '../api'
import { copyText } from '../format'
import { store } from '../store'
import Icon from '../components/Icon.vue'

const TMUX_KEYS = [
  { label: '脱离 Detach', seq: '\x02d', tip: 'Ctrl+B D 后台挂起保持训练运行' },
  { label: '翻页滚动', seq: '\x02[', tip: 'Ctrl+B [ 进入拷贝滚动模式' },
  { label: '退出翻页', seq: 'q', tip: '按 q 退出拷贝模式' },
  { label: '新窗口', seq: '\x02c', tip: 'Ctrl+B C 新建窗口' },
  { label: '切窗口', seq: '\x02n', tip: 'Ctrl+B N 切换到下一窗口' },
  { label: '左右分屏', seq: '\x02%', tip: 'Ctrl+B % 垂直分屏' },
  { label: '上下分屏', seq: '\x02"', tip: 'Ctrl+B " 水平分屏' },
]

const FWD_PRESETS = [
  { name: 'TensorBoard', port: 6006 },
  { name: 'Jupyter Lab', port: 8888 },
  { name: 'vLLM / FastAPI', port: 8000 },
  { name: 'Gradio Demo', port: 7860 },
]

const SNIP_KEY = 'gp_term_snippets'
const FONT_KEY = 'gp_term_font'
const THEME_KEY = 'gp_term_theme'

const DEFAULT_SNIPPETS = [
  { label: 'nvidia-smi', cmd: 'nvidia-smi\n' },
  { label: 'watch GPU', cmd: 'watch -n 1 nvidia-smi\n' },
  { label: 'tmux ls', cmd: 'tmux ls\n' },
  { label: 'df -h', cmd: 'df -h\n' },
  { label: 'free -h', cmd: 'free -h\n' },
  { label: 'htop', cmd: 'htop\n' },
  { label: 'clear', cmd: 'clear\n' },
]

const THEMES = {
  obsidian: {
    background: '#0B1019',
    foreground: '#E2E8F0',
    cursor: '#38BDF8',
    selectionBackground: 'rgba(56, 189, 248, 0.28)',
    black: '#1E293B',
    red: '#FB7185',
    green: '#2DD4BF',
    yellow: '#F59E0B',
    blue: '#38BDF8',
    magenta: '#A78BFA',
    cyan: '#22D3EE',
    white: '#E2E8F0',
  },
  midnight: {
    background: '#0F172A',
    foreground: '#E5EDF7',
    cursor: '#2DD4BF',
    selectionBackground: 'rgba(45, 212, 191, 0.28)',
    black: '#1E293B',
    red: '#F87171',
    green: '#34D399',
    yellow: '#FBBF24',
    blue: '#60A5FA',
    magenta: '#C084FC',
    cyan: '#38BDF8',
    white: '#F1F5F9',
  },
  paper: {
    background: '#F8FAFC',
    foreground: '#0F172A',
    cursor: '#0284C7',
    selectionBackground: 'rgba(2, 132, 199, 0.2)',
    black: '#0F172A',
    red: '#E11D48',
    green: '#0D9488',
    yellow: '#D97706',
    blue: '#0284C7',
    magenta: '#7C3AED',
    cyan: '#0891B2',
    white: '#E2E8F0',
  },
}

const route = useRoute()
const routeHostId = computed(() => Number(route.params.id))

const tabs = reactive([])
const activeKey = ref('')
const isFullscreen = ref(false)
const fontSize = ref(Number(localStorage.getItem(FONT_KEY) || 14))
const termTheme = ref(localStorage.getItem(THEME_KEY) || 'obsidian')
const nowTick = ref(Date.now())

const snippetDialog = ref(false)
const customSnippets = ref(loadCustomSnippets())
const newSnip = reactive({ label: '', cmd: '' })

// ---- tmux Workbench ----
const tmuxDrawerOpen = ref(false)
const tmuxLoading = ref(false)
const tmuxAvail = ref(true)
const tmuxSessions = ref([])
const newTmuxVisible = ref(false)
const creatingTmux = ref(false)
const tmuxForm = reactive({
  session_name: '',
  cwd: '',
  gpu_indices: [],
  command: '',
  reserve: true,
  reserve_title: '',
  reserve_hours: 4,
})
const capVisible = ref(false)
const capSession = ref('')
const capContent = ref('')
const fwdDialog = ref(false)

function fwdCmd(port) {
  const h = activeHost.value
  const u = h?.ssh_user || '<你的用户名>'
  return `ssh -p ${h?.ssh_port || 22} -N -L ${port}:127.0.0.1:${port} ${u}@${h?.ip || '<server-ip>'}`
}

async function copyFwd(port) {
  await copyText(fwdCmd(port))
  ElMessage.success('已复制 SSH 转发命令')
}

async function loadTmux() {
  if (!activeTab.value) return
  tmuxLoading.value = true
  try {
    const r = await get(`/api/tmux/${activeTab.value.hostId}/sessions`)
    tmuxAvail.value = r.tmux_available !== false
    tmuxSessions.value = r.sessions || []
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    tmuxLoading.value = false
  }
}

function toggleTmuxDrawer() {
  tmuxDrawerOpen.value = !tmuxDrawerOpen.value
  if (tmuxDrawerOpen.value) loadTmux()
}

function openNewTmux() {
  tmuxForm.session_name = `exp_${Math.floor(Date.now() / 1000) % 10000}`
  tmuxForm.cwd = ''
  tmuxForm.gpu_indices = []
  tmuxForm.command = ''
  tmuxForm.reserve = true
  tmuxForm.reserve_title = ''
  tmuxForm.reserve_hours = 4
  newTmuxVisible.value = true
}

async function createTmux() {
  if (!tmuxForm.session_name.trim()) return
  creatingTmux.value = true
  try {
    await post(`/api/tmux/${activeTab.value.hostId}/new`, { ...tmuxForm })
    ElMessage.success(`已创建 tmux 会话 ${tmuxForm.session_name}`)
    newTmuxVisible.value = false
    loadTmux()
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    creatingTmux.value = false
  }
}

function attachTmux(name) {
  sendSnippet(`tmux attach -t ${name}\n`)
}

async function captureTmux(name) {
  capSession.value = name
  try {
    const r = await get(`/api/tmux/${activeTab.value.hostId}/capture`, { session: name, lines: 120 })
    capContent.value = r.content || '(空屏幕)'
    capVisible.value = true
  } catch (e) {
    ElMessage.error(e.message)
  }
}

async function killTmux(name) {
  try {
    await ElMessageBox.confirm(`确认关闭 tmux 会话 ${name}？（其中进程会被终止）`, '关闭会话', { type: 'warning' })
    await post(`/api/tmux/${activeTab.value.hostId}/kill`, { session_name: name })
    ElMessage.success('已关闭')
    loadTmux()
  } catch (e) {
    if (e !== 'cancel' && e !== 'close' && e?.message) ElMessage.error(e.message)
  }
}

const allSnippets = computed(() => [...DEFAULT_SNIPPETS, ...customSnippets.value])
const activeTab = computed(() => tabs.find((t) => t.key === activeKey.value) || null)
const activeHost = computed(() =>
  activeTab.value ? store.hosts.find((h) => h.id === activeTab.value.hostId) : null
)

// Non-reactive runtime maps per tab key
const runtimes = new Map()
const wrapRefs = new Map()
let seq = 0
let clockTimer = null

function loadCustomSnippets() {
  try {
    return JSON.parse(localStorage.getItem(SNIP_KEY) || '[]')
  } catch {
    return []
  }
}

function addSnippet() {
  if (!newSnip.label.trim() || !newSnip.cmd.trim()) return
  customSnippets.value.push({
    label: newSnip.label.trim(),
    cmd: newSnip.cmd.endsWith('\n') ? newSnip.cmd : newSnip.cmd + '\n',
  })
  localStorage.setItem(SNIP_KEY, JSON.stringify(customSnippets.value))
  newSnip.label = ''
  newSnip.cmd = ''
}

function removeSnippet(idx) {
  customSnippets.value.splice(idx, 1)
  localStorage.setItem(SNIP_KEY, JSON.stringify(customSnippets.value))
}

function tabDot(s) {
  if (s === 'connected') return 'online'
  if (s === 'connecting') return 'unknown'
  return 'error'
}

function fmtElapsed(ts) {
  if (!ts) return ''
  const sec = Math.max(0, Math.floor((nowTick.value - ts) / 1000))
  const m = String(Math.floor(sec / 60)).padStart(2, '0')
  const s = String(sec % 60).padStart(2, '0')
  return `${m}:${s}`
}

function setWrapRef(key, el) {
  if (el) wrapRefs.set(key, el)
  else wrapRefs.delete(key)
}

function hostLabel(hid) {
  const h = store.hosts.find((x) => x.id === hid)
  return h ? h.name : `#${hid}`
}

function openHostTab(hostId) {
  seq += 1
  const key = `t-${seq}`
  const countSame = tabs.filter((t) => t.hostId === hostId).length
  const base = hostLabel(hostId)
  const tab = reactive({
    key,
    hostId,
    label: countSame ? `${base} (${countSame + 1})` : base,
    status: 'connecting',
    error: '',
    connectedAt: null,
  })
  tabs.push(tab)
  activeKey.value = key

  nextTick(() => mountTerminal(tab))
}

function mountTerminal(tab) {
  const el = wrapRefs.get(tab.key)
  if (!el) return
  const term = new Terminal({
    cursorBlink: true,
    fontSize: fontSize.value,
    fontFamily: '"JetBrains Mono", "Cascadia Code", Consolas, Menlo, monospace',
    theme: THEMES[termTheme.value] || THEMES.obsidian,
    scrollback: 6000,
    allowProposedApi: true,
  })
  const fit = new FitAddon()
  term.loadAddon(fit)
  term.open(el)
  fit.fit()
  term.focus()

  const rt = { term, fit, ws: null, ro: null }
  runtimes.set(tab.key, rt)

  term.onData((data) => {
    if (rt.ws && rt.ws.readyState === 1) rt.ws.send(data)
  })
  term.onResize(() => {
    if (rt.ws && rt.ws.readyState === 1) {
      rt.ws.send(JSON.stringify({ type: 'resize', cols: term.cols, rows: term.rows }))
    }
  })
  rt.ro = new ResizeObserver(() => {
    if (activeKey.value === tab.key) {
      try { fit.fit() } catch { /* ignore */ }
    }
  })
  rt.ro.observe(el)

  connectTab(tab)
}

function connectTab(tab) {
  const rt = runtimes.get(tab.key)
  if (!rt) return
  if (rt.ws) {
    try { rt.ws.close() } catch { /* ignore */ }
  }
  tab.error = ''
  tab.status = 'connecting'
  tab.connectedAt = null
  rt.term.reset()

  const proto = window.location.protocol === 'https:' ? 'wss://' : 'ws://'
  const url = `${proto}${window.location.host}/api/terminal/${tab.hostId}?token=${encodeURIComponent(getToken())}&cols=${rt.term.cols}&rows=${rt.term.rows}`
  const ws = new WebSocket(url)
  ws.binaryType = 'arraybuffer'
  rt.ws = ws

  ws.onopen = () => {
    tab.status = 'connected'
    tab.connectedAt = Date.now()
    ws.send(JSON.stringify({ type: 'resize', cols: rt.term.cols, rows: rt.term.rows }))
    if (activeKey.value === tab.key) rt.term.focus()
  }
  ws.onmessage = (ev) => {
    if (typeof ev.data === 'string') {
      try {
        const msg = JSON.parse(ev.data)
        if (msg.type === 'error') {
          tab.error = msg.message
          tab.status = 'closed'
        }
      } catch {
        rt.term.write(ev.data)
      }
    } else {
      rt.term.write(new Uint8Array(ev.data))
    }
  }
  ws.onclose = () => {
    if (tab.status !== 'closed') tab.status = 'closed'
  }
  ws.onerror = () => {
    if (!tab.error) tab.error = 'WebSocket 连接中断'
  }
}

function selectTab(key) {
  activeKey.value = key
  nextTick(() => {
    const rt = runtimes.get(key)
    if (rt) {
      try { rt.fit.fit() } catch { /* ignore */ }
      rt.term.focus()
    }
  })
}

function disposeTab(key) {
  const rt = runtimes.get(key)
  if (rt) {
    if (rt.ro) rt.ro.disconnect()
    if (rt.ws) {
      try { rt.ws.close() } catch { /* ignore */ }
    }
    rt.term.dispose()
    runtimes.delete(key)
  }
}

function closeTab(key) {
  const idx = tabs.findIndex((t) => t.key === key)
  if (idx === -1) return
  disposeTab(key)
  tabs.splice(idx, 1)
  if (activeKey.value === key && tabs.length) {
    selectTab(tabs[Math.max(0, idx - 1)].key)
  }
}

function reconnectActive() {
  if (activeTab.value) connectTab(activeTab.value)
}

function sendSnippet(cmd) {
  if (!activeTab.value) return
  const rt = runtimes.get(activeTab.value.key)
  if (!rt || !rt.ws || rt.ws.readyState !== 1) {
    ElMessage.warning('当前终端未连接')
    return
  }
  rt.ws.send(cmd)
  rt.term.focus()
}

function changeFont(delta) {
  fontSize.value = Math.min(22, Math.max(11, fontSize.value + delta))
  localStorage.setItem(FONT_KEY, String(fontSize.value))
  for (const rt of runtimes.values()) {
    rt.term.options.fontSize = fontSize.value
    try { rt.fit.fit() } catch { /* ignore */ }
  }
}

function applyAllThemes() {
  localStorage.setItem(THEME_KEY, termTheme.value)
  const theme = THEMES[termTheme.value] || THEMES.obsidian
  for (const rt of runtimes.values()) {
    rt.term.options.theme = theme
  }
}

watch(routeHostId, (newId) => {
  if (!newId) return
  const existing = tabs.find((t) => t.hostId === newId)
  if (existing) selectTab(existing.key)
  else openHostTab(newId)
})

watch(() => store.hosts.length, () => {
  for (const t of tabs) {
    if (t.label.startsWith('#')) t.label = hostLabel(t.hostId)
  }
})

onMounted(() => {
  openHostTab(routeHostId.value)
  clockTimer = setInterval(() => { nowTick.value = Date.now() }, 1000)
})

onBeforeUnmount(() => {
  clearInterval(clockTimer)
  for (const key of Array.from(runtimes.keys())) {
    disposeTab(key)
  }
})
</script>

<style scoped>
.term-deck {
  display: flex;
  flex-direction: column;
  height: calc(100vh - 90px);
  min-height: 480px;
  gap: 8px;
}

.term-deck.fullscreen {
  position: fixed;
  inset: 0;
  z-index: 999;
  height: 100vh;
  padding: 10px;
  background: var(--bg-canvas);
}

.tab-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 6px 10px;
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: 11px;
  flex-wrap: wrap;
}

.tabs-scroll {
  display: flex;
  align-items: center;
  gap: 6px;
  overflow-x: auto;
  flex: 1;
}

.t-tab {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 5px 10px;
  border-radius: 7px;
  border: 1px solid transparent;
  background: var(--bg-elevated);
  color: var(--text-secondary);
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
}

.t-tab.active {
  background: var(--accent-primary-soft);
  border-color: var(--border-accent);
  color: var(--accent-primary);
}

.t-dur {
  font-size: 10.5px;
  color: var(--text-muted);
}

.t-close {
  border: none;
  background: transparent;
  color: var(--text-muted);
  font-size: 14px;
  line-height: 1;
  cursor: pointer;
  padding: 0 2px;
}

.t-close:hover { color: var(--accent-hot); }

.add-tab {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 5px 9px;
  border-radius: 7px;
  border: 1px dashed var(--border-strong);
  background: transparent;
  color: var(--text-secondary);
  font-size: 12px;
  cursor: pointer;
}

.add-tab:hover {
  border-color: var(--accent-primary);
  color: var(--accent-primary);
}

.term-tools {
  display: flex;
  align-items: center;
  gap: 6px;
}

.tool-btn {
  height: 28px;
  min-width: 28px;
  padding: 0 7px;
  border-radius: 6px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-secondary);
  font-size: 12px;
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}

.tool-btn:hover {
  color: var(--text-primary);
  border-color: var(--border-strong);
}

.font-read {
  font-size: 11.5px;
  color: var(--text-muted);
  min-width: 32px;
  text-align: center;
}

.snippet-bar {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: 10px;
  flex-wrap: wrap;
}

.sb-label {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--text-muted);
  margin-right: 4px;
}

.snip-btn {
  padding: 3px 9px;
  border-radius: 6px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-secondary);
  font-size: 11.5px;
  cursor: pointer;
}

.snip-btn:hover {
  border-color: var(--border-accent);
  color: var(--accent-primary);
}

.snip-add {
  padding: 3px 8px;
  border-radius: 6px;
  border: 1px dashed var(--border-strong);
  background: transparent;
  color: var(--text-muted);
  font-size: 11.5px;
  cursor: pointer;
}

.snip-add:hover { color: var(--text-primary); }

.spacer { flex: 1; }

.sb-info {
  font-size: 11.5px;
  color: var(--text-muted);
}

.term-stage {
  flex: 1;
  min-width: 0;
  min-height: 360px;
  border-radius: 12px;
  border: 1px solid var(--border-subtle);
  padding: 10px;
  overflow: hidden;
  position: relative;
}

.term-body {
  flex: 1;
  min-height: 0;
  display: flex;
  gap: 10px;
}

.tool-active {
  background: var(--accent-primary-soft) !important;
  border-color: var(--border-accent) !important;
  color: var(--accent-primary) !important;
}

.sb-sep { color: var(--border-strong); margin: 0 2px; }
.tmux-key { background: var(--accent-primary-soft); border-color: var(--border-accent); color: var(--accent-primary); }

.tmux-side {
  width: 280px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.ts-head {
  padding: 10px 12px;
  border-bottom: 1px solid var(--border-subtle);
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 13px;
}
.ts-ops { display: flex; gap: 5px; }
.ts-list { flex: 1; overflow-y: auto; padding: 10px; display: flex; flex-direction: column; gap: 8px; }
.ts-item { padding: 9px 10px; border-radius: 10px; background: var(--bg-elevated); border: 1px solid var(--border-subtle); }
.ts-top { display: flex; justify-content: space-between; align-items: center; gap: 6px; margin-bottom: 7px; font-size: 12.5px; }
.ts-btns { display: flex; gap: 5px; }
.ts-btn {
  flex: 1;
  padding: 4px 6px;
  border-radius: 6px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-secondary);
  font-size: 11.5px;
  cursor: pointer;
}
.ts-btn.primary { background: var(--accent-primary-soft); color: var(--accent-primary); border-color: var(--border-accent); font-weight: 600; }
.ts-btn.danger { color: var(--accent-hot); }

.cap-pre {
  margin: 0;
  padding: 12px;
  border-radius: 10px;
  background: #0f172a;
  color: #e2e8f0;
  font-size: 12px;
  max-height: 60vh;
  overflow: auto;
}

.fwd-list { display: flex; flex-direction: column; gap: 10px; }
.fwd-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 10px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
}
.tiny { font-size: 11px; }
.small { font-size: 12px; }

.term-pane {
  width: 100%;
  height: 100%;
}

.snip-form {
  display: flex;
  gap: 8px;
  margin-bottom: 12px;
}

.snip-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.snip-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--bg-elevated);
  font-size: 12.5px;
}

.muted { color: var(--text-muted); }
</style>
