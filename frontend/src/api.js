const TOKEN_KEY = 'gp_token'

export const getToken = () => localStorage.getItem(TOKEN_KEY) || ''
export const setToken = (t) => {
  if (t) localStorage.setItem(TOKEN_KEY, t)
  else localStorage.removeItem(TOKEN_KEY)
}

export class ApiError extends Error {
  constructor(message, status) {
    super(message)
    this.status = status
  }
}

function detailText(d) {
  if (d == null) return ''
  if (typeof d === 'string') return d
  if (Array.isArray(d)) {
    return d.map((x) => (x && x.msg ? `${(x.loc || []).slice(-1)[0] || ''}: ${x.msg}` : String(x))).join('; ')
  }
  return JSON.stringify(d)
}

export async function api(path, { method = 'GET', body, params } = {}) {
  const url = new URL(path, window.location.origin)
  if (params) {
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') url.searchParams.set(k, String(v))
    })
  }
  const headers = {}
  const tok = getToken()
  if (tok) headers.Authorization = 'Bearer ' + tok

  let payload
  if (body instanceof FormData) {
    payload = body
  } else if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    payload = JSON.stringify(body)
  }

  let resp
  try {
    resp = await fetch(url, { method, headers, body: payload })
  } catch (e) {
    throw new ApiError('网络错误：' + e.message, 0)
  }

  if (resp.status === 401) {
    setToken('')
    if (!window.location.pathname.startsWith('/login')) {
      window.location.href = '/login'
    }
    throw new ApiError('未登录或登录已过期', 401)
  }

  if (!resp.ok) {
    let msg = ''
    try {
      const j = await resp.json()
      msg = detailText(j.detail ?? j)
    } catch (e) {
      msg = resp.statusText
    }
    throw new ApiError(msg || `请求失败（${resp.status}）`, resp.status)
  }

  const ct = resp.headers.get('content-type') || ''
  if (ct.includes('application/json')) return resp.json()
  return resp
}

export const get = (path, params) => api(path, { params })
export const post = (path, body, params) => api(path, { method: 'POST', body, params })
export const put = (path, body, params) => api(path, { method: 'PUT', body, params })
export const patch = (path, body, params) => api(path, { method: 'PATCH', body, params })
export const del = (path, body, params) => api(path, { method: 'DELETE', body, params })

/** 带令牌下载文件 / 目录（目录后端会打包成 zip）。 */
export async function downloadFile(hostId, path, filename) {
  const blob = await fetchFileBlob(hostId, path)
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = filename || 'download'
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(a.href), 30000)
}

/** 获取文件二进制 Blob（用于下载或图片在线预览）。 */
export async function fetchFileBlob(hostId, path) {
  const url = new URL(`/api/files/${hostId}/download`, window.location.origin)
  url.searchParams.set('path', path)
  const resp = await fetch(url, { headers: { Authorization: 'Bearer ' + getToken() } })
  if (!resp.ok) {
    let msg = resp.statusText
    try {
      const j = await resp.json()
      msg = detailText(j.detail ?? j)
    } catch (e) { /* ignore */ }
    throw new ApiError(msg || `请求失败（${resp.status}）`, resp.status)
  }
  return resp.blob()
}

/** 带实时进度的文件上传（XHR 支持 onprogress）。 */
export function uploadFileWithProgress(hostId, path, file, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', `/api/files/${hostId}/upload`)
    const tok = getToken()
    if (tok) xhr.setRequestHeader('Authorization', 'Bearer ' + tok)
    xhr.upload.onprogress = (ev) => {
      if (ev.lengthComputable && onProgress) {
        onProgress(Math.round((ev.loaded / ev.total) * 100), ev.loaded, ev.total)
      }
    }
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText))
        } catch {
          resolve({ ok: true })
        }
      } else {
        let msg = xhr.statusText
        try {
          const j = JSON.parse(xhr.responseText)
          msg = detailText(j.detail ?? j)
        } catch { /* ignore */ }
        reject(new ApiError(msg || `上传失败（${xhr.status}）`, xhr.status))
      }
    }
    xhr.onerror = () => reject(new ApiError('上传网络中断', 0))
    const form = new FormData()
    form.append('path', path || '')
    form.append('file', file)
    xhr.send(form)
  })
}
