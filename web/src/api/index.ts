/** 统一 API 客户端：自动带令牌、统一解包 code/message/data。 */
import { ElMessage } from 'element-plus'

const TOKEN_KEY = 'ops_token'

export function getToken(): string {
  return localStorage.getItem(TOKEN_KEY) || ''
}
export function setToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token)
}
export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY)
}

export interface ApiResult<T = any> {
  code: number
  message: string
  data: T
}

async function request<T = any>(url: string, options: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(options.headers as Record<string, string> || {}),
  }
  const token = getToken()
  if (token) headers['Authorization'] = `Bearer ${token}`
  // 没有超时的话，后端一个卡住的请求会让页面永远转圈，用户只能刷新；
  // 120s 覆盖采集/巡检这类耗时接口，超时后给出可读提示。
  const ctrl = new AbortController()
  const timer = window.setTimeout(() => ctrl.abort(), 120000)
  let res: Response
  try {
    res = await fetch(url, { ...options, headers, signal: ctrl.signal })
  } catch (e: any) {
    if (e?.name === 'AbortError') {
      const msg = '请求超时（120s），请到对应页面查看任务是否已在后台完成'
      ElMessage.error(msg)
      throw new Error(msg)
    }
    throw e
  } finally {
    window.clearTimeout(timer)
  }
  let payload: ApiResult<T>
  try {
    payload = await res.json()
  } catch {
    throw new Error(`HTTP ${res.status} 响应格式错误`)
  }
  if (!res.ok || payload.code !== 0) {
    if (res.status === 401) {
      clearToken()
      if (location.hash !== '#/login') location.hash = '#/login'
    }
    // FastAPI 参数校验错误（422）返回 {detail:[...]}，取出具体字段提示，避免只显示“请求失败 422”
    const detail = (payload as any)?.detail
    const detailMsg = Array.isArray(detail)
      ? detail.map((d: any) => `${(d.loc || []).slice(1).join('.')}: ${d.msg}`).join('; ')
      : ''
    const msg = payload?.message || detailMsg || `请求失败 (${res.status})`
    ElMessage.error(msg)
    throw new Error(msg)
  }
  return payload.data
}

export const api = {
  get: <T = any>(url: string) => request<T>(url),
  post: <T = any>(url: string, body?: any, headers?: Record<string, string>) =>
    request<T>(url, { method: 'POST', body: JSON.stringify(body || {}), headers }),
  put: <T = any>(url: string, body?: any) =>
    request<T>(url, { method: 'PUT', body: JSON.stringify(body || {}) }),
  delete: <T = any>(url: string) => request<T>(url, { method: 'DELETE' }),

  /** 下载文件（带 token），从 Content-Disposition 解析文件名。 */
  download: async (url: string): Promise<void> => {
    const token = getToken()
    const res = await fetch(url, { headers: token ? { Authorization: `Bearer ${token}` } : {} })
    if (!res.ok) throw new Error(`下载失败 (${res.status})`)
    const disposition = res.headers.get('Content-Disposition') || ''
    // 后端同时给 filename=（ASCII 兜底）与 filename*=UTF-8''（真名）；
    // 优先用后者，否则中文名会被浏览器退化成乱码或纯 ASCII 名。
    let filename = ''
    const star = disposition.match(/filename\*=UTF-8''([^;]+)/i)
    if (star) {
      try { filename = decodeURIComponent(star[1].trim()) } catch { /* 落到兜底分支 */ }
    }
    if (!filename) {
      const plain = disposition.match(/filename="?([^";]+)"?/i)
      filename = plain ? plain[1] : (url.split('/').pop() || 'download')
    }
    const blob = await res.blob()
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = filename
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    URL.revokeObjectURL(a.href)
  },

  /** 上传文件并解析（multipart/form-data）。 */
  upload: <T = any>(url: string, file: File): Promise<T> => {
    const form = new FormData()
    form.append('file', file)
    const token = getToken()
    return fetch(url, {
      method: 'POST',
      body: form,
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    }).then(async (res) => {
      const payload = await res.json()
      if (!res.ok || payload.code !== 0) throw new Error(payload?.message || `上传失败 (${res.status})`)
      return payload.data
    })
  },
}

/** SSE 订阅：返回取消函数。EventSource 无法自定义头，令牌通过 query 传（后端 current_user 已兼容）。 */
export function subscribeSSE(
  url: string,
  handlers: Record<string, (data: any) => void>,
  lastEventId = 0,
): () => void {
  const token = getToken()
  const endpoint = `${url}?last_event_id=${lastEventId}&token=${encodeURIComponent(token)}`
  const source = new EventSource(endpoint)
  for (const [event, handler] of Object.entries(handlers)) {
    source.addEventListener(event, (e: MessageEvent) => {
      try { handler(JSON.parse(e.data)) } catch { /* ignore */ }
    })
  }
  return () => source.close()
}
