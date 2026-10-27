import request from './request'
import type { Session, Message, Knowledge, Diagnosis, User, ChatSettings, Favorite, Feedback, CaseRecord } from '@/types'

// 本地 CPU 推理可能持续数分钟，普通数据请求仍使用默认超时。
const INFERENCE_TIMEOUT = 600000

// Auth API
export const authApi = {
  login: (username: string, password: string) =>
    request.post<{ access_token: string; token_type: string }>('/auth/login', new URLSearchParams({ username, password }), {
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    }),

  register: (data: { username: string; password: string; email?: string }) =>
    request.post<User>('/auth/register', data),

  getMe: () => request.get<User>('/auth/me'),

  sendPhoneCode: (phone: string) => request.post<{ success: boolean; dev_code?: string }>('/auth/send-code', { phone }),

  verifyPhoneCode: (phone: string, code: string) =>
    request.post<{ access_token: string; token_type: string; user: User }>('/auth/verify-code', { phone, code }),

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

  healthCheck: () => request.get('/health'),
}

// Session API
export const sessionApi = {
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

  getMessages: (id: string, limit?: number) =>
    request.get<Message[]>(`/sessions/${id}/messages`, { params: { limit } }),

  addMessage: (id: string, message: Partial<Message>) =>
    request.post<Message>(`/sessions/${id}/messages`, message),

  export: (id: string, format: 'markdown' | 'json' | 'txt' = 'markdown') =>
    request.post<{ content: string; filename: string }>(`/sessions/${id}/export`, { format }),
}

// Chat API
export const chatApi = {
  sendMessage: (data: { session_id: string; content: string }) =>
    request.post<{ success: boolean; content: string; sources: string[] }>('/chat', data, { timeout: INFERENCE_TIMEOUT }),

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
    session_id: string
    content: string
    text_provider?: string
    model?: string
    temperature?: number
    max_tokens?: number
    use_rag?: boolean
  }): AsyncGenerator<any> {
    const token = localStorage.getItem('token')
    const controller = new AbortController()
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
      if (!resp.ok) {
        const err = await resp.text()
        throw new Error(`HTTP ${resp.status}: ${err}`)
      }
      const reader = resp.body!.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop() || ''
        for (const line of lines) {
          const trimmed = line.trim()
          if (trimmed.startsWith('data: ')) {
            try {
              yield JSON.parse(trimmed.slice(6))
            } catch {
              /* skip malformed */
            }
          }
        }
      }
    } finally {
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
    return request.post<{ success: boolean; content: string; image_analysis: any }>('/chat/vision/upload', formData, {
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
    request.post<{ success: boolean; url?: string; error?: string }>('/chat/audio/synthesize', { text, voice_provider }),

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

  restoreVersion: (id: string, versionId: string) =>
    request.post<Knowledge>(`/knowledge/${id}/versions/${versionId}/restore`),

  create: (data: Partial<Knowledge>) => request.post<Knowledge>('/knowledge', data),

  update: (id: string, data: Partial<Knowledge>) => request.put<Knowledge>(`/knowledge/${id}`, data),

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

  rebuildIndex: () => request.post('/knowledge/rebuild-index'),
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
export const feedbackApi = {
  create: (data: { message_id?: string; session_id?: string; rating: number; category?: string; comment?: string }) =>
    request.post<{ success: boolean; feedback: Feedback }>('/feedback', data),

  listMine: () => request.get<Feedback[]>('/feedback/me'),

  listAll: (params?: { session_id?: string }) => request.get<Feedback[]>('/feedback', { params }),

  stats: () => request.get<{ total: number; average_rating: number; negative_count: number; by_category: Record<string, number>; by_rating: Record<string, number> }>('/feedback/stats'),

  update: (id: string, data: { status: string; reply?: string }) =>
    request.put<{ success: boolean; feedback: Feedback }>(`/feedback/${id}`, data),
}

// Favorites API
export const favoriteApi = {
  create: (data: { item_type: string; item_id?: string; title?: string; content?: string; metadata?: Record<string, any> }) =>
    request.post<{ success: boolean; favorited: boolean; favorite: Favorite }>('/favorites', data),

  list: (item_type?: string) => request.get<Favorite[]>('/favorites', { params: { item_type } }),

  check: (item_type: string, item_id: string) =>
    request.get<{ favorited: boolean; favorite_id: string | null }>('/favorites/check', { params: { item_type, item_id } }),

  remove: (favoriteId: string) => request.delete(`/favorites/${favoriteId}`),
}

// Cases API (案例库)
export const caseApi = {
  list: (params?: { crop?: string; skip?: number; limit?: number }) =>
    request.get<CaseRecord[]>('/cases', { params }),

  get: (id: string) => request.get<CaseRecord>(`/cases/${id}`),

  // expert/admin 管理
  listAll: (params?: { status?: string; crop?: string }) => request.get<any[]>('/expert/cases', { params }),

  pending: (params?: { status?: string }) => request.get<any[]>('/expert/pending', { params }),

  review: (diagnosisId: string, data: { final_diagnosis: string; treatment_advice?: string; prevention_advice?: string; expert_notes?: string; create_case?: boolean }) =>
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
