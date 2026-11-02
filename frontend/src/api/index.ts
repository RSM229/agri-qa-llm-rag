import request, { handleUnauthorized, assertSecureTransport } from './request'
import { useAuthStore } from '@/stores/auth'
import type { Session, Message, Knowledge, Diagnosis, User, ChatSettings, Favorite, Feedback, CaseRecord } from '@/types'

// 本地 CPU 推理可能持续数分钟，普通数据请求仍使用默认超时。
const INFERENCE_TIMEOUT = 600000

// Auth API
export const authApi = {
  login: (username: string, password: string) =>
    request.post<{ access_token: string; token_type: string }>('/auth/login', new URLSearchParams({ username, password }), {
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    }),

  issueInvitation: (data: { username: string; email?: string }) =>
    request.post<{ invitation_code: string; expires_at: string }>('/auth/registration-invitations', data),

  register: (data: { username: string; password: string; email?: string; invitation_code: string }) =>
    request.post<User>('/auth/register', data),

  logout: (token: string) => request.post('/auth/logout', null, { headers: { Authorization: `Bearer ${token}` } }),

  getMe: () => request.get<User>('/auth/me'),

  updateProfile: (data: { avatar?: string; region?: string; crops?: string[] }) =>
    request.put<User>('/auth/me', data),

  changePassword: (old_password: string, new_password: string) =>
    request.put('/auth/password', { old_password, new_password }),

  getSettings: () => request.get<{ settings: ChatSettings }>('/auth/settings'),

  updateSettings: (settings: ChatSettings) =>
    request.put('/auth/settings', { settings }),

  listUsers: (params?: { keyword?: string; role?: string; skip?: number; limit?: number }) =>
    request.get<User[]>('/auth/users', { params }),

  updateUser: (id: string, data: { role?: string; region?: string }) =>
    request.put<User>(`/auth/users/${id}/role`, data),

  deleteUser: (username: string) =>
    request.delete(`/auth/delete/${username}`),

  resetUserPassword: (userId: string, password: string) =>
    request.put(`/auth/users/${userId}/password`, { new_password: password }),

  healthCheck: () => request.get('/health/details'),
}

// Session API
export const sessionApi = {
  listAll: async () => {
    const sessions: Session[] = []
    const seen = new Set<string>()
    for (let skip = 0; ; skip += 200) {
      const page = await request.get<Session[]>('/sessions', { params: { skip, limit: 200 } })
      for (const item of page) {
        if (!seen.has(item.id)) { sessions.push(item); seen.add(item.id) }
      }
      if (page.length < 200) return sessions
    }
  },
  create: (data: { title?: string; session_type?: string }) =>
    request.post<Session>('/sessions', data),

  list: (params?: { session_type?: string; skip?: number; limit?: number }) =>
    request.get<Session[]>('/sessions', { params }),

  get: (id: string) => request.get<Session>(`/sessions/${id}`),

  update: (id: string, data: { title?: string; status?: string }) =>
    request.put<Session>(`/sessions/${id}`, data),

  delete: (id: string) => request.delete(`/sessions/${id}`),

  clear: (session_type: 'chat' | 'diagnosis' | 'image' | 'all') =>
    request.delete(`/sessions/clear/${session_type}`),

  getMessages: (id: string, limit?: number, before_sequence?: number) =>
    request.get<Message[]>(`/sessions/${id}/messages`, { params: { limit, before_sequence } }),

  addMessage: (id: string, message: Partial<Message>) =>
    request.post<Message>(`/sessions/${id}/messages`, message),

  export: (id: string, format: 'markdown' | 'json' | 'txt' = 'markdown') =>
    request.post<{ content: string; filename: string }>(`/sessions/${id}/export`, { format }),
}

// Chat API
export const chatApi = {
  sendMessage: (data: { session_id: string; content: string; request_id?: string }) =>
    request.post<{ success: boolean; content: string; sources: string[] }>('/chat', { ...data, request_id: data.request_id || crypto.randomUUID() }, { timeout: INFERENCE_TIMEOUT }),

  streamMessage: (data: {
    session_id: string
    content: string
    text_provider?: string
    model?: string
    temperature?: number
    max_tokens?: number
    use_rag?: boolean
  }) =>
    request.post('/chat/stream', data, {
      responseType: 'stream',
      timeout: INFERENCE_TIMEOUT,
      headers: { Accept: 'text/event-stream' },
    }),

  streamChat: async function* (data: {
    request_id?: string
    session_id: string
    content: string
    text_provider?: string
    model?: string
    temperature?: number
    max_tokens?: number
    use_rag?: boolean
  }, signal?: AbortSignal): AsyncGenerator<any> {
    assertSecureTransport()
    const token = useAuthStore().token
    const controller = new AbortController()
    const abort = () => controller.abort()
    if (signal?.aborted) controller.abort()
    signal?.addEventListener('abort', abort, { once: true })
    try {
      const resp = await fetch('/api/chat/stream', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'text/event-stream',
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify(data),
        signal: controller.signal,
      })
      if (resp.status === 401) handleUnauthorized(token)
      if (!resp.ok) {
        const err = await resp.text()
        throw new Error(`HTTP ${resp.status}: ${err}`)
      }
      const reader = resp.body!.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      let completed = false
      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop() || ''
        for (const line of lines) {
          const trimmed = line.trim()
          if (trimmed.startsWith('data:')) {
            try {
              const event = JSON.parse(trimmed.slice(5).trimStart())
              if (!event || !['message', 'sources', 'error', 'done'].includes(event.type)) {
                throw new Error('Invalid SSE event')
              }
              if (event.type === 'done') completed = true
              yield event
            } catch {
              throw new Error('回答数据格式异常，请刷新查看已保存结果')
            }
          }
        }
      }
      if (!completed) throw new Error('回答连接已中断，请重试')
    } finally {
      signal?.removeEventListener('abort', abort)
      controller.abort()
    }
  },

  visionAnalysis: (data: { session_id: string; image_base64: string; prompt?: string; vision_provider?: string }) =>
    request.post<{ success: boolean; content: string; image_analysis: any }>('/chat/vision', data, { timeout: INFERENCE_TIMEOUT }),

  visionUpload: (session_id: string, file: File, prompt?: string, vision_provider?: string) => {
    const formData = new FormData()
    formData.append('file', file)
    formData.append('session_id', session_id)
    if (prompt) formData.append('prompt', prompt)
    if (vision_provider) formData.append('vision_provider', vision_provider)
    return request.post<{ success: boolean; content: string; image_analysis: any; message_id: string }>('/chat/vision/upload', formData, {
      timeout: INFERENCE_TIMEOUT,
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  transcribeAudio: (file: File, session_id?: string, voice_provider?: string, dialect?: string) => {
    const formData = new FormData()
    formData.append('file', file)
    if (session_id) formData.append('session_id', session_id)
    if (voice_provider) formData.append('voice_provider', voice_provider)
    if (dialect) formData.append('dialect', dialect)
    return request.post<{ success: boolean; text: string }>('/chat/audio/transcribe', formData, {
      timeout: INFERENCE_TIMEOUT,
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  synthesizeAudio: (text: string, voice_provider?: string) =>
    request.post<{ success: boolean; url?: string; error?: string }>('/chat/audio/synthesize', { text, voice_provider }, {
      // 后端 TTS 子进程/合成期限为 120s，客户端留足余量避免提前中断（B6-9）。
      timeout: 125000,
    }),

  ragSearch: (content: string) =>
    request.post<{ success: boolean; enabled: boolean; results: any[]; entities: any }>('/chat/search', { content }),

  startDiagnosis: (data: {
    session_id: string
    crop: string
    symptoms: string
    conditions?: string
    medications?: string
    images?: string[]
  }) =>
    request.post<{
      success: boolean
      diagnosis_id: string
      status: string
      candidates: any[]
      questions: string[]
      message: string
    }>('/chat/diagnosis', data, { timeout: INFERENCE_TIMEOUT }),

  continueDiagnosis: (diagnosis_id: string, user_response: string, skip = false) =>
    request.post(`/chat/diagnosis/${diagnosis_id}/continue`, { user_response, skip }, { timeout: INFERENCE_TIMEOUT }),

  getDiagnosis: (diagnosis_id: string) =>
    request.get<Diagnosis>(`/chat/diagnosis/${diagnosis_id}`),

  listDiagnoses: (params?: { status?: string; skip?: number; limit?: number }) =>
    request.get<Diagnosis[]>('/chat/diagnosis', { params }),
}

// Knowledge API
export const knowledgeApi = {
  list: (params?: { keyword?: string; category?: string; crop?: string; pest_disease?: string; status?: string; skip?: number; limit?: number }) =>
    request.get<Knowledge[]>('/knowledge', { params }),

  getCategories: () => request.get<{ categories: string[]; crops: string[]; pest_diseases: string[] }>('/knowledge/categories'),

  get: (id: string) => request.get<Knowledge>(`/knowledge/${id}`),

  versions: (id: string) => request.get<any[]>(`/knowledge/${id}/versions`),

  restoreVersion: (id: string, versionId: string, expectedVersion: number) =>
    request.post<Knowledge>(`/knowledge/${id}/versions/${versionId}/restore`, null, { params: { expected_version: expectedVersion } }),

  create: (data: Partial<Knowledge>) => request.post<Knowledge>('/knowledge', data),

  update: (id: string, data: Partial<Knowledge> & { expected_version: number }) => request.put<Knowledge>(`/knowledge/${id}`, data),

  delete: (id: string) => request.delete(`/knowledge/${id}`),

  bulkImport: (data: { directory: string; category?: string; crop?: string; pest_disease?: string; source?: string }) =>
    request.post('/knowledge/import', data),

  importJson: (file: File) => {
    const formData = new FormData()
    formData.append('file', file)
    return request.post('/knowledge/import/json', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  // B7-8：索引重建可能耗时数分钟，单独放宽超时（10 分钟），避免沿用默认 60s 误判超时。
  rebuildIndex: () => request.post('/knowledge/rebuild-index', {}, { timeout: 600000 }),
}

// File API
export const fileApi = {
  upload: (file: File, session_id?: string) => {
    const formData = new FormData()
    formData.append('file', file)
    if (session_id) formData.append('session_id', session_id)
    return request.post<{ success: boolean; file_id: string; filename: string; url: string }>('/files/upload', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  get: (filename: string) => `${import.meta.env.VITE_API_BASE || '/api'}/files/${filename}`,

  delete: (file_id: string) => request.delete(`/files/${file_id}`),
}

// Feedback API
export const learningApi = {
  capabilities: () => request.get<any>('/learning/capabilities'),
  stats: () => request.get<any>('/learning/stats'),
  indexHealth: () => request.get<any>('/learning/index-health'),
  retryIndex: (id: string) => request.post<any>(`/learning/index-retry/${id}`, {}, { timeout: INFERENCE_TIMEOUT }),
  memory: () => request.get<any>('/learning/memory'),
  saveMemory: (data: any) => request.put('/learning/memory', data),
  clearMemory: () => request.delete('/learning/memory'),
  submit: (data: any) => request.post('/learning/samples', data),
  mine: (skip = 0) => request.get<any[]>('/learning/samples/me', { params: { skip, limit: 50 } }),
  withdraw: (id: string) => request.delete(`/learning/samples/${id}`),
  reviewQueue: (status = 'pending', skip = 0) => request.get<any[]>('/learning/review', { params: { status, skip, limit: 50 } }),
  review: (id: string, data: any) => request.post(`/learning/samples/${id}/review`, data),
  image: (id: string) => request.get<Blob>(`/learning/samples/${id}/image`, { responseType: 'blob' }),
  export: (kind: string) => request.get<Blob>(`/learning/datasets/${kind}`, { responseType: 'blob', timeout: 120000 }),
  weather: (data: any) => request.post<any>('/learning/tools/weather', data),
  search: (query: string) => request.post<any>('/learning/tools/search', { query }),
  plant: (file_id: string) => request.post<any>('/learning/tools/plant', { file_id }, { timeout: INFERENCE_TIMEOUT }),
}

export const feedbackApi = {
  create: (data: { message_id?: string; session_id?: string; rating: number; category?: string; comment?: string }) =>
    request.post<{ success: boolean; feedback: Feedback }>('/feedback', data),

  listMine: () => request.get<Feedback[]>('/feedback/me'),

  listAll: (params?: { session_id?: string }) => request.get<Feedback[]>('/feedback', { params }),

  stats: () => request.get<{ total: number; average_rating: number; negative_count: number; by_category: Record<string, number>; by_rating: Record<string, number> }>('/feedback/stats'),

  // B7-6：expected_version 为可选乐观锁，携带旧版本号时若已被他人处理会返回 409。
  update: (id: string, data: { status?: string; reply?: string; expected_version?: number }) =>
    request.put<{ success: boolean; feedback: Feedback }>(`/feedback/${id}`, data),
}

// Favorites API
export const favoriteApi = {
  create: (data: { item_type: string; item_id?: string; title?: string; content?: string; metadata?: Record<string, any> }) =>
    request.post<{ success: boolean; favorited: boolean; favorite: Favorite }>('/favorites', data),

  // B7-11：支持分页，避免一次性加载全部收藏。
  list: (item_type?: string, skip = 0, limit = 20) =>
    request.get<Favorite[]>('/favorites', { params: { item_type, skip, limit } }),

  check: (item_type: string, item_id: string) =>
    request.get<{ favorited: boolean; favorite_id: string | null }>('/favorites/check', { params: { item_type, item_id } }),

  remove: (favoriteId: string) => request.delete(`/favorites/${favoriteId}`),
}

// Cases API (案例库)
export const caseApi = {
  diagnosis: (id: string) => request.get<Diagnosis>(`/expert/diagnoses/${id}`),
  list: (params?: { crop?: string; skip?: number; limit?: number }) =>
    request.get<CaseRecord[]>('/cases', { params }),

  get: (id: string) => request.get<CaseRecord>(`/cases/${id}`),

  // expert/admin 管理
  listAll: (params?: { status?: string; crop?: string }) => request.get<any[]>('/expert/cases', { params }),

  pending: (params?: { status?: string }) => request.get<any[]>('/expert/pending', { params }),

  reviseOrphan: (id: string, data: { revision_note: string; final_result: string; treatment_result: string; question: string; publication_confirmed: boolean }) => request.post(`/expert/cases/${id}/revise`, data),

  review: (diagnosisId: string, data: { expected_version: number; final_diagnosis: string; treatment_advice?: string; prevention_advice?: string; expert_notes?: string; create_case?: boolean }) =>
    request.post(`/expert/review/${diagnosisId}`, data),

  create: (data: Partial<CaseRecord>) => request.post('/expert/cases', data),

  update: (id: string, data: Partial<CaseRecord>) => request.put(`/expert/cases/${id}`, data),

  remove: (id: string) => request.delete(`/expert/cases/${id}`),
}

// Admin API
export const adminApi = {
  stats: () => request.get<Record<string, any>>('/admin/stats'),

  logs: (params?: { level?: string; module?: string; skip?: number; limit?: number }) =>
    request.get<any[]>('/admin/logs', { params }),

  listSources: () => request.get<any[]>('/admin/knowledge-sources'),

  createSource: (data: { name: string; url?: string; publisher?: string; description?: string; reliability?: number }) =>
    request.post('/admin/knowledge-sources', data),

  updateSource: (id: string, data: Record<string, any>) =>
    request.put(`/admin/knowledge-sources/${id}`, data),

  deleteSource: (id: string) => request.delete(`/admin/knowledge-sources/${id}`),
}

// Health check
export const healthApi = {
  check: () => request.get('/health'),
}
