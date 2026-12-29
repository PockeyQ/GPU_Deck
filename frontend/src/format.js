export function fmtBytes(n) {
  if (n === null || n === undefined || Number.isNaN(n)) return '-'
  const units = ['B', 'KB', 'MB', 'GB', 'TB', 'PB']
  let v = Number(n)
  let i = 0
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024
    i += 1
  }
  return (i === 0 ? v.toFixed(0) : v.toFixed(v >= 100 ? 0 : 1)) + ' ' + units[i]
}

export function fmtGiB(n) {
  if (n === null || n === undefined || Number.isNaN(n)) return '-'
  const gb = Number(n) / (1024 ** 3)
  return (gb >= 100 ? gb.toFixed(0) : gb.toFixed(1)) + 'G'
}

export function fmtDuration(sec) {
  if (sec === null || sec === undefined) return '-'
  sec = Math.max(0, Math.floor(sec))
  const d = Math.floor(sec / 86400)
  const h = Math.floor((sec % 86400) / 3600)
  const m = Math.floor((sec % 3600) / 60)
  if (d > 0) return `${d}天${h}小时`
  if (h > 0) return `${h}小时${m}分`
  if (m > 0) return `${m}分${sec % 60}秒`
  return `${sec}秒`
}

export function fmtTime(ts) {
  if (!ts) return '-'
  const d = new Date(ts * 1000)
  const p = (x) => String(x).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}

export function fmtShortTime(ts) {
  if (!ts) return '-'
  const d = new Date(ts * 1000)
  const p = (x) => String(x).padStart(2, '0')
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

export const CACHE_CATEGORY_META = {
  hf_cache: { label: 'HF 模型缓存', color: 'warning' },
  pip_cache: { label: 'Pip/UV 缓存', color: 'info' },
  torch_cache: { label: 'Torch/Triton 缓存', color: 'warning' },
  conda: { label: 'Conda 环境/包', color: 'primary' },
  wandb: { label: 'WandB 日志', color: 'info' },
  checkpoints: { label: 'Checkpoints/输出', color: 'danger' },
  cache: { label: '临时缓存', color: 'warning' },
  other: { label: '业务数据', color: '' },
}

export function fmtRel(ts) {
  if (!ts) return '从未'
  const diff = Date.now() / 1000 - ts
  if (diff < 60) return `${Math.max(0, Math.floor(diff))}秒前`
  if (diff < 3600) return `${Math.floor(diff / 60)}分钟前`
  if (diff < 86400) return `${Math.floor(diff / 3600)}小时前`
  return `${Math.floor(diff / 86400)}天前`
}

export function pct(v) {
  return v === null || v === undefined ? '-' : Number(v).toFixed(1) + '%'
}

export function memPct(g) {
  if (!g || !g.mem_total) return 0
  return Math.min(100, Math.round((100 * (g.mem_used || 0)) / g.mem_total))
}

export function gpuFreeBytes(g) {
  if (!g || !g.mem_total) return 0
  return Math.max(0, (g.mem_total || 0) - (g.mem_used || 0))
}

export function isGpuIdle(g) {
  if (!g) return false
  const util = g.util ?? 0
  const mp = memPct(g)
  return util < 10 && mp < 12
}

export function shortGpuName(name) {
  if (!name) return 'GPU'
  return name
    .replace(/NVIDIA\s+/i, '')
    .replace(/GeForce\s+/i, '')
    .replace(/Quadro\s+/i, '')
    .replace(/Ada Generation/i, 'Ada')
    .trim()
}

export function utilColor(u) {
  if (u === null || u === undefined) return 'var(--text-muted)'
  if (u < 15) return 'var(--accent-idle)'
  if (u < 75) return 'var(--accent-primary)'
  if (u < 92) return 'var(--accent-load)'
  return 'var(--accent-hot)'
}

export function memColor(p) {
  if (p >= 90) return 'var(--accent-hot)'
  if (p >= 70) return 'var(--accent-load)'
  return 'var(--accent-primary)'
}

export function tempColor(t) {
  if (t === null || t === undefined) return 'var(--text-muted)'
  if (t >= 82) return 'var(--accent-hot)'
  if (t >= 68) return 'var(--accent-load)'
  return 'var(--accent-idle)'
}

export function diskStatus(p) {
  if (p >= 90) return 'var(--accent-hot)'
  if (p >= 80) return 'var(--accent-load)'
  return 'var(--accent-idle)'
}

export const STATUS_TEXT = { online: '在线', offline: '离线', error: '异常', unknown: '未知' }

export const AUDIT_META = {
  login: { label: '登录成功', type: 'success' },
  login_failed: { label: '登录失败', type: 'danger' },
  password_changed: { label: '修改密码', type: 'warning' },
  terminal_open: { label: '打开终端', type: 'primary' },
  terminal_close: { label: '关闭终端', type: 'info' },
  file_download: { label: '下载文件', type: 'primary' },
  file_upload: { label: '上传文件', type: 'primary' },
  file_write: { label: '编辑文件', type: 'warning' },
  file_mkdir: { label: '新建目录', type: 'info' },
  file_rename: { label: '重命名', type: 'info' },
  file_chmod: { label: '修改权限', type: 'warning' },
  file_delete: { label: '删除文件', type: 'danger' },
  process_kill: { label: '终止进程', type: 'warning' },
  credential_saved: { label: '保存凭据', type: 'success' },
  credential_deleted: { label: '清除凭据', type: 'warning' },
  collect_triggered: { label: '手动采集', type: 'info' },
  collect_all_triggered: { label: '全量采集', type: 'info' },
  rollup_triggered: { label: '手动降采样', type: 'info' },
  host_up: { label: '主机恢复', type: 'success' },
  host_down: { label: '主机离线', type: 'danger' },
  host_key_pinned: { label: '固定指纹', type: 'info' },
  host_key_reset: { label: '重置指纹', type: 'warning' },
  host_created: { label: '新增主机', type: 'success' },
  host_updated: { label: '编辑主机', type: 'info' },
  host_deleted: { label: '删除主机', type: 'danger' },
  user_created: { label: '新增用户', type: 'success' },
  user_updated: { label: '编辑用户', type: 'info' },
  user_deleted: { label: '删除用户', type: 'danger' },
  os_user_provisioned: { label: '跨机开号', type: 'success' },
  announcement_created: { label: '发布公告', type: 'primary' },
  announcement_updated: { label: '更新公告', type: 'info' },
  announcement_deleted: { label: '删除公告', type: 'warning' },
  reservation_created: { label: '显卡预约', type: 'success' },
  reservation_updated: { label: '修改预约', type: 'info' },
  reservation_heartbeat: { label: '预约续期', type: 'info' },
  reservation_released: { label: '释放预约', type: 'success' },
  reservation_cancelled: { label: '取消预约', type: 'warning' },
  agent_login: { label: 'Agent 登录', type: 'primary' },
  agent_login_failed: { label: 'Agent 失败', type: 'danger' },
  agent_token_created: { label: '签发 PAT', type: 'success' },
  agent_token_revoked: { label: '吊销 PAT', type: 'warning' },
  agent_tmux_launch: { label: 'Agent 启任务', type: 'primary' },
  tmux_created: { label: '新建 tmux', type: 'primary' },
  tmux_killed: { label: '关闭 tmux', type: 'warning' },
  tmux_send: { label: 'tmux 发命令', type: 'info' },
  file_tail_open: { label: '追踪日志', type: 'info' },
}

export async function copyText(text) {
  if (navigator.clipboard && window.isSecureContext) {
    await navigator.clipboard.writeText(text)
    return
  }
  const ta = document.createElement('textarea')
  ta.value = text
  ta.style.position = 'fixed'
  ta.style.opacity = '0'
  document.body.appendChild(ta)
  ta.select()
  document.execCommand('copy')
  ta.remove()
}
