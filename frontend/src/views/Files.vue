<template>
  <div
    class="files-page"
    @dragover.prevent="dragging = true"
    @dragleave.self="dragging = false"
    @drop.prevent="onDrop"
  >
    <!-- Top Switcher & Action Bar -->
    <div class="files-top">
      <div class="host-pills">
        <button class="back-btn" @click="$router.push(`/host/${id}`)" title="返回节点详情">
          <Icon name="arrow-left" :size="15" />
        </button>
        <button
          v-for="h in store.hosts"
          :key="h.id"
          class="hp-item"
          :class="{ active: h.id === id }"
          @click="$router.push(`/host/${h.id}/files`)"
        >
          <span class="beacon" :class="h.status" />
          <span>{{ h.name }}</span>
        </button>
      </div>

      <div class="top-actions">
        <el-upload
          :show-file-list="false"
          :http-request="doUpload"
          multiple
          :disabled="!hasCred"
        >
          <el-button size="small" type="primary" :disabled="!hasCred">
            <Icon name="upload" :size="14" style="margin-right: 5px" /> 上传文件
          </el-button>
        </el-upload>
        <el-button size="small" :disabled="!hasCred" @click="createFile">新建文件</el-button>
        <el-button size="small" :disabled="!hasCred" @click="mkdir">新建目录</el-button>
        <el-button size="small" @click="$router.push(`/host/${id}/terminal`)">
          <Icon name="terminal" :size="14" style="margin-right: 5px" /> 终端
        </el-button>
        <el-button size="small" :loading="loading" @click="load">刷新</el-button>
      </div>
    </div>

    <el-alert
      v-if="!hasCred && metaLoaded"
      type="warning"
      show-icon
      :closable="false"
    >
      <template #title>
        尚未配置 <b>{{ hostName }}</b> 的 SSH 凭据，
        <el-link type="primary" @click="$router.push('/credentials')">前往“我的凭据”填写</el-link>
        后即可管理你的家目录文件。
      </template>
    </el-alert>

    <el-alert v-if="error" type="error" :title="error" show-icon :closable="false" />

    <!-- Active Upload Queue -->
    <div v-if="uploads.length" class="panel upload-queue">
      <div v-for="u in uploads" :key="u.id" class="uq-row">
        <span class="mono uq-name">{{ u.name }}</span>
        <div class="uq-track">
          <div class="uq-fill" :style="{ width: u.pct + '%' }" />
        </div>
        <span class="num uq-pct">{{ u.status === 'done' ? '完成' : u.status === 'error' ? '失败' : u.pct + '%' }}</span>
      </div>
    </div>

    <!-- Main File Browser Panel -->
    <section class="panel browser" :class="{ dragging }">
      <div v-if="dragging && hasCred" class="drop-overlay">
        <Icon name="upload" :size="30" />
        <div>松开鼠标即可上传到 <b class="mono">~/{{ path }}</b></div>
      </div>

      <div class="browser-bar">
        <div class="crumbs-wrap">
          <button
            class="up-btn"
            :disabled="!path"
            title="返回上一级"
            @click="goParent"
          >
            ..
          </button>
          <el-breadcrumb separator="/">
            <el-breadcrumb-item>
              <button class="crumb-btn mono" @click="go('')">{{ home || '~' }}</button>
            </el-breadcrumb-item>
            <el-breadcrumb-item v-for="(p, i) in parts" :key="i">
              <button class="crumb-btn mono" @click="go(parts.slice(0, i + 1).join('/'))">{{ p }}</button>
            </el-breadcrumb-item>
          </el-breadcrumb>
          <button class="mini-copy" title="复制当前目录绝对路径" @click="copyCurPath">
            <Icon name="copy" :size="13" />
          </button>
        </div>

        <div class="browser-tools">
          <el-input
            v-model="search"
            size="small"
            clearable
            placeholder="过滤当前目录…"
            style="width: 180px"
          >
            <template #prefix><Icon name="search" :size="13" /></template>
          </el-input>
          <el-select v-model="sortBy" size="small" style="width: 120px">
            <el-option label="按名称" value="name" />
            <el-option label="按大小" value="size" />
            <el-option label="按修改时间" value="mtime" />
          </el-select>
          <el-checkbox v-model="showHidden" size="small" border>显示隐藏文件</el-checkbox>
        </div>
      </div>

      <div class="table-wrap">
        <el-table :data="visibleEntries" v-loading="loading" size="small" empty-text="空目录（可拖拽本地文件到此处直接上传）">
          <el-table-column label="名称" min-width="280">
            <template #default="{ row }">
              <div class="name-cell">
                <Icon
                  :name="row.type === 'dir' ? 'folder' : row.type === 'link' ? 'link' : isImage(row.name) ? 'image' : 'file'"
                  :size="15"
                  :style="{ color: row.type === 'dir' ? 'var(--accent-load)' : isImage(row.name) ? 'var(--accent-idle)' : 'var(--text-muted)' }"
                />
                <button
                  v-if="row.type === 'dir'"
                  class="file-link dir"
                  @click="openDir(row)"
                >
                  {{ row.name }}
                </button>
                <span v-else-if="row.type === 'link'" class="mono muted">{{ row.name }}</span>
                <button v-else class="file-link" @click="openItem(row)">
                  {{ row.name }}
                </button>
              </div>
            </template>
          </el-table-column>

          <el-table-column label="大小" width="110">
            <template #default="{ row }">
              <span class="num muted">{{ row.type === 'dir' ? '—' : fmtBytes(row.size) }}</span>
            </template>
          </el-table-column>

          <el-table-column label="修改时间" width="170">
            <template #default="{ row }">
              <span class="num muted">{{ fmtTime(row.mtime) }}</span>
            </template>
          </el-table-column>

          <el-table-column label="权限" width="82">
            <template #default="{ row }">
              <span class="pill pill-muted mono">{{ row.mode }}</span>
            </template>
          </el-table-column>

          <el-table-column label="操作" width="370" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="row.type === 'file' && isLogLike(row.name)"
                link
                type="success"
                size="small"
                @click="openTail(row)"
              >
                实时追踪
              </el-button>
              <el-button
                v-if="row.type === 'file'"
                link
                type="primary"
                size="small"
                @click="openItem(row)"
              >
                {{ isImage(row.name) ? '预览' : '编辑' }}
              </el-button>
              <el-button link type="primary" size="small" @click="doDownload(row)">
                {{ row.type === 'dir' ? '打包下载' : '下载' }}
              </el-button>
              <el-button link size="small" @click="copyItemPath(row)">复制路径</el-button>
              <el-button link size="small" @click="rename(row)">重命名</el-button>
              <el-button link size="small" @click="chmod(row)">权限</el-button>
              <el-button link type="danger" size="small" @click="remove(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>

      <div class="browser-foot num">
        <span>共 {{ visibleEntries.length }} 项<template v-if="hiddenCount && !showHidden">（已隐藏 {{ hiddenCount }} 个点文件）</template></span>
        <span>支持将本地文件直接拖拽至窗口上传 · 目录下载自动流式打包 ZIP</span>
      </div>
    </section>

    <!-- Code / Text Editor Dialog -->
    <el-dialog
      v-model="editorVisible"
      width="82%"
      top="4vh"
      :close-on-click-modal="false"
    >
      <template #header>
        <div class="ed-header">
          <span class="mono">{{ editing?.path }}</span>
          <span v-if="editorDirty" class="pill pill-load">未保存</span>
          <span class="muted num small">{{ lineCount }} 行 · {{ fmtBytes(editorBytes) }}</span>
          <div style="flex: 1" />
          <el-checkbox v-model="wordWrap" size="small">自动换行</el-checkbox>
        </div>
      </template>
      <textarea
        v-model="editorContent"
        class="code-area mono"
        :class="{ nowrap: !wordWrap }"
        spellcheck="false"
        @keydown.ctrl.s.prevent="saveEditor"
        @keydown.meta.s.prevent="saveEditor"
        @keydown.tab.prevent="insertTab"
      />
      <template #footer>
        <span class="muted small" style="float: left; line-height: 32px">快捷键 Ctrl+S 快速保存</span>
        <el-button @click="editorVisible = false">关闭</el-button>
        <el-button type="primary" :loading="saving" @click="saveEditor">保存修改</el-button>
      </template>
    </el-dialog>

    <!-- Image Preview Dialog -->
    <el-dialog v-model="imgVisible" :title="imgTitle" width="70%" top="5vh" @closed="revokeImg">
      <div class="img-box">
        <img v-if="imgUrl" :src="imgUrl" :alt="imgTitle" />
      </div>
    </el-dialog>

    <!-- Real-Time Training Log Tailer Dialog (WebSocket tail -F + Live Loss Mini Chart) -->
    <el-dialog
      v-model="tailVisible"
      width="86%"
      top="4vh"
      @closed="closeTail"
    >
      <template #header>
        <div class="tail-head">
          <span class="beacon" :class="tailStatus === 'live' ? 'online pulse' : 'error'" />
          <span class="mono"><b>{{ tailPath }}</b></span>
          <span class="pill" :class="tailStatus === 'live' ? 'pill-idle' : 'pill-load'">
            {{ tailStatus === 'live' ? '实时追踪中' : tailStatus === 'connecting' ? '连接中…' : '已断开' }}
          </span>
          <span class="muted num small">{{ tailLines.length }} 行</span>
          <div style="flex: 1" />
          <el-input v-model="tailFilter" size="small" clearable placeholder="过滤关键词 (如 loss / ERROR)" style="width: 200px" />
          <el-checkbox v-model="tailAutoScroll" size="small" border>自动滚底</el-checkbox>
          <el-checkbox v-if="lossSeries[0]?.points?.length" v-model="showLossChart" size="small" border>Loss 趋势图</el-checkbox>
          <el-button size="small" @click="tailLines = []">清屏</el-button>
        </div>
      </template>

      <div v-if="showLossChart && lossSeries[0]?.points?.length" class="loss-chart-box">
        <LineChart :series="lossSeries" unit="" :height="150" />
      </div>

      <el-alert v-if="tailError" type="error" :title="tailError" :closable="false" style="margin-bottom: 8px" />

      <div ref="tailBoxRef" class="tail-console mono">
        <div
          v-for="(ln, idx) in filteredTailLines"
          :key="idx"
          class="t-line"
          :class="lineTone(ln)"
        >{{ ln }}</div>
        <div v-if="!filteredTailLines.length" class="muted">等待日志输出…</div>
      </div>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { downloadFile, fetchFileBlob, get, getToken, post, put, uploadFileWithProgress } from '../api'
import { copyText, fmtBytes, fmtTime } from '../format'
import { store } from '../store'
import Icon from '../components/Icon.vue'
import LineChart from '../components/LineChart.vue'

const IMAGE_EXTS = /\.(png|jpe?g|gif|webp|svg|bmp|ico)$/i
const LOG_EXTS = /\.(log|out|err|txt|jsonl|csv|nohup)$/i

const route = useRoute()
const id = computed(() => Number(route.params.id))

const hostName = ref(`#${id.value}`)
const hasCred = ref(false)
const metaLoaded = ref(false)
const home = ref('')
const path = ref('')
const entries = ref([])
const loading = ref(false)
const error = ref('')
const dragging = ref(false)
const search = ref('')
const sortBy = ref('name')
const showHidden = ref(false)
const uploads = reactive([])

const editorVisible = ref(false)
const editorContent = ref('')
const editorInitial = ref('')
const editing = ref(null)
const saving = ref(false)
const wordWrap = ref(false)

const imgVisible = ref(false)
const imgUrl = ref('')
const imgTitle = ref('')

const parts = computed(() => path.value.split('/').filter(Boolean))
const editorDirty = computed(() => editorContent.value !== editorInitial.value)
const lineCount = computed(() => (editorContent.value ? editorContent.value.split('\n').length : 0))
const editorBytes = computed(() => new Blob([editorContent.value]).size)

const hiddenCount = computed(() => entries.value.filter((e) => e.name.startsWith('.')).length)

const visibleEntries = computed(() => {
  const q = search.value.trim().toLowerCase()
  const list = entries.value.filter((e) => {
    if (!showHidden.value && e.name.startsWith('.')) return false
    if (q && !e.name.toLowerCase().includes(q)) return false
    return true
  })
  return list.slice().sort((a, b) => {
    if ((a.type === 'dir') !== (b.type === 'dir')) return a.type === 'dir' ? -1 : 1
    if (sortBy.value === 'size') return (b.size || 0) - (a.size || 0)
    if (sortBy.value === 'mtime') return (b.mtime || 0) - (a.mtime || 0)
    return a.name.toLowerCase().localeCompare(b.name.toLowerCase())
  })
})

function isImage(name) {
  return IMAGE_EXTS.test(name || '')
}

function isLogLike(name) {
  return LOG_EXTS.test(name || '') || /log|train|eval|stdout|stderr/i.test(name || '')
}

// ---- WebSocket Live Log Tailer ----
const tailVisible = ref(false)
const tailPath = ref('')
const tailStatus = ref('connecting')
const tailError = ref('')
const tailLines = ref([])
const tailFilter = ref('')
const tailAutoScroll = ref(true)
const showLossChart = ref(true)
const tailBoxRef = ref(null)
let tailWs = null
let tailPartial = ''

const filteredTailLines = computed(() => {
  const q = tailFilter.value.trim().toLowerCase()
  if (!q) return tailLines.value
  return tailLines.value.filter((l) => l.toLowerCase().includes(q))
})

const lossSeries = computed(() => {
  const pts = []
  const re = /\b(?:train_)?loss\s*[:=]\s*([0-9]+(?:\.[0-9]+)?(?:e[-+]?\d+)?)/i
  const baseTs = Date.now() / 1000 - tailLines.value.length
  let idx = 0
  for (const l of tailLines.value) {
    const m = l.match(re)
    if (m) {
      const v = Number(m[1])
      if (Number.isFinite(v) && v < 1e6) {
        pts.push([baseTs + idx, Number(v.toFixed(5))])
        idx += 1
      }
    }
  }
  return pts.length >= 2 ? [{ name: '提取 Loss 变化', points: pts.slice(-300) }] : []
})

function lineTone(ln) {
  if (/error|exception|traceback|cuda out of memory|oom|nan\b|killed/i.test(ln)) return 'tone-err'
  if (/warn|warning|retry|timeout/i.test(ln)) return 'tone-warn'
  if (/loss\s*[:=]|epoch|step|eval|acc|saved|checkpoint/i.test(ln)) return 'tone-ok'
  return ''
}

function openTail(row) {
  closeTail()
  tailPath.value = fullPath(row)
  tailLines.value = []
  tailError.value = ''
  tailStatus.value = 'connecting'
  tailPartial = ''
  tailVisible.value = true

  const proto = window.location.protocol === 'https:' ? 'wss://' : 'ws://'
  const url = `${proto}${window.location.host}/api/files/${id.value}/tail?path=${encodeURIComponent(tailPath.value)}&lines=250&token=${encodeURIComponent(getToken())}`
  tailWs = new WebSocket(url)
  tailWs.onmessage = (ev) => {
    try {
      const msg = JSON.parse(ev.data)
      if (msg.type === 'ready') {
        tailStatus.value = 'live'
      } else if (msg.type === 'error') {
        tailError.value = msg.message
        tailStatus.value = 'closed'
      } else if (msg.type === 'data') {
        const combined = tailPartial + (msg.text || '')
        const parts = combined.split(/\r?\n/)
        tailPartial = parts.pop() || ''
        if (parts.length) {
          const next = tailLines.value.concat(parts)
          tailLines.value = next.length > 2000 ? next.slice(-2000) : next
          if (tailAutoScroll.value) {
            nextTick(() => {
              if (tailBoxRef.value) tailBoxRef.value.scrollTop = tailBoxRef.value.scrollHeight
            })
          }
        }
      }
    } catch { /* ignore */ }
  }
  tailWs.onclose = () => {
    if (tailStatus.value !== 'closed') tailStatus.value = 'closed'
  }
  tailWs.onerror = () => {
    if (!tailError.value) tailError.value = '日志流连接中断'
  }
}

function closeTail() {
  if (tailWs) {
    try { tailWs.close() } catch { /* ignore */ }
    tailWs = null
  }
}

onBeforeUnmount(closeTail)

async function loadCredState() {
  try {
    const hosts = store.hosts.length ? store.hosts : await get('/api/hosts')
    const h = hosts.find((x) => x.id === id.value)
    if (h) {
      hostName.value = h.name
      hasCred.value = h.has_credential
    }
  } catch { /* ignore */ }
  metaLoaded.value = true
}

async function load() {
  if (!hasCred.value) return
  loading.value = true
  error.value = ''
  try {
    const r = await get(`/api/files/${id.value}/list`, { path: path.value })
    entries.value = r.entries || []
    home.value = r.home || home.value
  } catch (e) {
    error.value = e.message
    entries.value = []
  } finally {
    loading.value = false
  }
}

const join = (...xs) => xs.filter((x) => x !== '' && x != null).join('/')
const fullPath = (row) => join(path.value, row.name)

function go(p) {
  path.value = p
  load()
}

function goParent() {
  if (!path.value) return
  const ps = parts.value.slice(0, -1)
  go(ps.join('/'))
}

function openDir(row) {
  go(fullPath(row))
}

function doDownload(row) {
  const p = fullPath(row)
  const name = row.type === 'dir' ? row.name + '.zip' : row.name
  downloadFile(id.value, p, name).catch((e) => ElMessage.error(e.message))
}

async function openItem(row) {
  if (row.type === 'dir') return
  if (isImage(row.name)) {
    if ((row.size || 0) > 15 * 1024 * 1024) {
      ElMessage.warning('图片超过 15MB，请直接下载查看')
      return
    }
    try {
      const blob = await fetchFileBlob(id.value, fullPath(row))
      revokeImg()
      imgUrl.value = URL.createObjectURL(blob)
      imgTitle.value = row.name
      imgVisible.value = true
    } catch (e) {
      ElMessage.error(e.message)
    }
    return
  }
  try {
    const r = await get(`/api/files/${id.value}/read`, { path: fullPath(row) })
    editing.value = { path: fullPath(row), size: r.size }
    editorContent.value = r.content
    editorInitial.value = r.content
    editorVisible.value = true
  } catch (e) {
    ElMessage.warning(e.message)
  }
}

function revokeImg() {
  if (imgUrl.value) {
    URL.revokeObjectURL(imgUrl.value)
    imgUrl.value = ''
  }
}

function insertTab(ev) {
  const el = ev.target
  const s = el.selectionStart
  const e = el.selectionEnd
  editorContent.value = editorContent.value.slice(0, s) + '  ' + editorContent.value.slice(e)
  requestAnimationFrame(() => {
    el.selectionStart = el.selectionEnd = s + 2
  })
}

async function saveEditor() {
  if (!editing.value) return
  saving.value = true
  try {
    await put(`/api/files/${id.value}/write`, {
      path: editing.value.path,
      content: editorContent.value,
    })
    editorInitial.value = editorContent.value
    ElMessage.success('已保存')
    load()
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    saving.value = false
  }
}

async function createFile() {
  try {
    const { value } = await ElMessageBox.prompt('新文件名（如 run.sh / notes.md）', '新建文件', {
      inputPattern: /^[^/\\]+$/,
      inputErrorMessage: '不能包含 / 或 \\',
    })
    const target = join(path.value, value.trim())
    await put(`/api/files/${id.value}/write`, { path: target, content: '' })
    ElMessage.success('已创建文件')
    await load()
    editing.value = { path: target, size: 0 }
    editorContent.value = ''
    editorInitial.value = ''
    editorVisible.value = true
  } catch (e) {
    if (e !== 'cancel' && e !== 'close' && e?.message) ElMessage.error(e.message)
  }
}

async function mkdir() {
  try {
    const { value } = await ElMessageBox.prompt('目录名', '新建目录', {
      inputPattern: /^[^/\\]+$/,
      inputErrorMessage: '不能包含 / 或 \\',
    })
    await post(`/api/files/${id.value}/mkdir`, { path: join(path.value, value.trim()) })
    ElMessage.success('已创建目录')
    load()
  } catch (e) {
    if (e !== 'cancel' && e !== 'close' && e?.message) ElMessage.error(e.message)
  }
}

async function rename(row) {
  try {
    const { value } = await ElMessageBox.prompt('新名称', '重命名', {
      inputValue: row.name,
      inputPattern: /^[^/\\]+$/,
      inputErrorMessage: '不能包含 / 或 \\',
    })
    await post(`/api/files/${id.value}/rename`, { path: fullPath(row), new_name: value.trim() })
    ElMessage.success('已重命名')
    load()
  } catch (e) {
    if (e !== 'cancel' && e !== 'close' && e?.message) ElMessage.error(e.message)
  }
}

async function chmod(row) {
  try {
    const { value } = await ElMessageBox.prompt('八进制权限，例如 644 / 755 / 600', '修改权限', {
      inputValue: row.mode,
      inputPattern: /^[0-7]{3,4}$/,
      inputErrorMessage: '请输入 3~4 位八进制数',
    })
    await post(`/api/files/${id.value}/chmod`, { path: fullPath(row), mode: value.trim() })
    ElMessage.success('已修改权限')
    load()
  } catch (e) {
    if (e !== 'cancel' && e !== 'close' && e?.message) ElMessage.error(e.message)
  }
}

async function remove(row) {
  const isDir = row.type === 'dir'
  try {
    await ElMessageBox.confirm(
      isDir
        ? `将递归删除目录 ${row.name} 及全部子内容，操作不可恢复。确定吗？`
        : `确定删除文件 ${row.name} 吗？不可恢复。`,
      '删除确认',
      { type: 'warning', confirmButtonText: '删除', confirmButtonClass: 'el-button--danger' }
    )
    await post(`/api/files/${id.value}/delete`, { path: fullPath(row), recursive: isDir })
    ElMessage.success('已删除')
    load()
  } catch (e) {
    if (e !== 'cancel' && e !== 'close' && e?.message) ElMessage.error(e.message)
  }
}

async function uploadSingle(file) {
  const rec = reactive({ id: Date.now() + Math.random(), name: file.name, pct: 0, status: 'uploading' })
  uploads.push(rec)
  try {
    await uploadFileWithProgress(id.value, path.value, file, (pct) => { rec.pct = pct })
    rec.pct = 100
    rec.status = 'done'
    ElMessage.success(`已上传 ${file.name}`)
    load()
  } catch (e) {
    rec.status = 'error'
    ElMessage.error(`${file.name} 上传失败：${e.message}`)
  } finally {
    setTimeout(() => {
      const i = uploads.indexOf(rec)
      if (i !== -1) uploads.splice(i, 1)
    }, 3500)
  }
}

function doUpload({ file }) {
  return uploadSingle(file)
}

function onDrop(ev) {
  dragging.value = false
  if (!hasCred.value) return
  const files = Array.from(ev.dataTransfer?.files || [])
  files.forEach((f) => uploadSingle(f))
}

async function copyCurPath() {
  const abs = home.value ? (path.value ? `${home.value}/${path.value}` : home.value) : `~/${path.value}`
  try {
    await copyText(abs)
    ElMessage.success(`已复制路径 ${abs}`)
  } catch { /* ignore */ }
}

async function copyItemPath(row) {
  const rel = fullPath(row)
  const abs = home.value ? `${home.value}/${rel}` : `~/${rel}`
  try {
    await copyText(abs)
    ElMessage.success(`已复制 ${abs}`)
  } catch { /* ignore */ }
}

watch(id, () => {
  path.value = String(route.query.path || '')
  loadCredState().then(load)
})

onMounted(() => {
  if (route.query.path) path.value = String(route.query.path)
  loadCredState().then(load)
})
</script>

<style scoped>
.files-page {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.files-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.host-pills {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.back-btn {
  width: 32px;
  height: 32px;
  border-radius: 8px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-secondary);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}

.hp-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 32px;
  padding: 0 11px;
  border-radius: 8px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-secondary);
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
}

.hp-item.active {
  background: var(--accent-primary-soft);
  border-color: var(--border-accent);
  color: var(--accent-primary);
}

.top-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.upload-queue {
  padding: 10px 16px;
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.uq-row {
  display: grid;
  grid-template-columns: 200px 1fr 50px;
  align-items: center;
  gap: 12px;
  font-size: 12px;
}

.uq-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.uq-track {
  height: 6px;
  border-radius: 99px;
  background: var(--bg-inset);
  overflow: hidden;
}

.uq-fill {
  height: 100%;
  background: var(--accent-primary);
  transition: width 150ms ease;
}

.uq-pct { text-align: right; color: var(--text-secondary); }

.browser {
  position: relative;
  overflow: hidden;
}

.browser.dragging {
  border-color: var(--accent-primary);
}

.drop-overlay {
  position: absolute;
  inset: 0;
  z-index: 20;
  background: rgba(11, 17, 28, 0.78);
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  color: var(--accent-primary);
  font-size: 15px;
  pointer-events: none;
}

.browser-bar {
  padding: 12px 16px;
  border-bottom: 1px solid var(--border-subtle);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.crumbs-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.up-btn {
  height: 26px;
  padding: 0 8px;
  border-radius: 6px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-secondary);
  font-family: var(--font-mono);
  font-size: 12px;
  cursor: pointer;
}

.up-btn:disabled { opacity: 0.4; cursor: not-allowed; }

.crumb-btn {
  border: none;
  background: transparent;
  color: var(--text-primary);
  font-size: 13px;
  cursor: pointer;
  padding: 2px 4px;
  border-radius: 4px;
}

.crumb-btn:hover {
  background: var(--bg-hover);
  color: var(--accent-primary);
}

.mini-copy {
  width: 26px;
  height: 26px;
  border-radius: 6px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-muted);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}

.mini-copy:hover { color: var(--accent-primary); }

.browser-tools {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.name-cell {
  display: flex;
  align-items: center;
  gap: 8px;
}

.file-link {
  border: none;
  background: transparent;
  color: var(--text-primary);
  font-size: 13px;
  cursor: pointer;
  padding: 0;
  text-align: left;
}

.file-link.dir { font-weight: 600; }
.file-link:hover { color: var(--accent-primary); }

.browser-foot {
  padding: 10px 16px;
  border-top: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  display: flex;
  justify-content: space-between;
  font-size: 11.5px;
  color: var(--text-muted);
  flex-wrap: wrap;
  gap: 6px;
}

.ed-header {
  display: flex;
  align-items: center;
  gap: 10px;
  padding-right: 28px;
}

.code-area {
  width: 100%;
  height: 64vh;
  min-height: 360px;
  padding: 14px;
  border-radius: 10px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-inset);
  color: var(--text-primary);
  font-size: 13px;
  line-height: 1.55;
  resize: vertical;
  outline: none;
}

.code-area.nowrap {
  white-space: pre;
  overflow-x: auto;
}

.img-box {
  display: flex;
  justify-content: center;
  align-items: center;
  max-height: 70vh;
  overflow: auto;
  background: var(--bg-inset);
  border-radius: 10px;
  padding: 12px;
}

.img-box img {
  max-width: 100%;
  max-height: 65vh;
  border-radius: 6px;
}

.small { font-size: 11.5px; }
.muted { color: var(--text-muted); }

.tail-head { display: flex; align-items: center; gap: 9px; padding-right: 26px; flex-wrap: wrap; }
.loss-chart-box {
  margin-bottom: 10px;
  padding: 8px 10px;
  border-radius: 10px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
}
.tail-console {
  height: 60vh;
  min-height: 320px;
  overflow: auto;
  padding: 12px 14px;
  border-radius: 10px;
  background: #0f172a;
  color: #e2e8f0;
  font-size: 12px;
  line-height: 1.55;
}
.t-line { white-space: pre-wrap; word-break: break-all; }
.t-line.tone-err { color: #fda4af; background: rgba(244, 63, 94, 0.14); padding: 0 4px; border-radius: 3px; }
.t-line.tone-warn { color: #fcd34d; }
.t-line.tone-ok { color: #5eead4; }
</style>
