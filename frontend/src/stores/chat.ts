import { defineStore } from 'pinia'
import { ref, computed, watch } from 'vue'
import { sessionApi, chatApi } from '@/api'
import { useAuthStore } from '@/stores/auth'
import type { Session, Message } from '@/types'

export const useChatStore = defineStore('chat', () => {
  const sessions = ref<Session[]>([])
  const currentSessionId = ref<string | null>(null)
  const messages = ref<Record<string, Message[]>>({})
  const isTyping = ref(false)
  const currentDiagnosis = ref<any>(null)
  const authStore = useAuthStore()
  let revision = 0
  const messageVersions: Record<string, number> = {}
  const touchMessages = (id: string) => { messageVersions[id] = (messageVersions[id] || 0) + 1 }
  let messageSequence = 0
  const localMessageId = () => `msg-${Date.now()}-${++messageSequence}`
  const streams = new Set<AbortController>()
  const activeRequests = new Set<object>()
  function finishRequest(request: object) {
    activeRequests.delete(request)
    isTyping.value = activeRequests.size > 0
  }
  function resetUserState() {
    revision++
    streams.forEach(controller => controller.abort())
    streams.clear()
    activeRequests.clear()
    Object.values(messages.value).flat().forEach(message => message.images?.forEach(url => {
      if (url.startsWith('blob:')) URL.revokeObjectURL(url)
    }))
    sessions.value = []
    currentSessionId.value = null
    messages.value = {}
    currentDiagnosis.value = null
    isTyping.value = false
  }
  watch([() => authStore.sessionVersion, () => authStore.user?.id], resetUserState, { flush: 'sync' })

  const currentSession = computed(() => {
    return sessions.value.find((s) => s.id === currentSessionId.value) || null
  })

  const currentMessages = computed(() => {
    return currentSessionId.value ? messages.value[currentSessionId.value] || [] : []
  })

  async function loadSessions(session_type?: string) {
    const scope = revision
    try {
      const data: Session[] = []
      const seen = new Set<string>()
      for (let skip = 0; ; skip += 200) {
        const page = await sessionApi.list({ session_type, skip, limit: 200 })
        if (scope !== revision) return
        for (const item of page) {
          if (!seen.has(item.id)) { data.push(item); seen.add(item.id) }
        }
        if (page.length < 200) break
      }
      if (scope !== revision) return
      sessions.value = data
      if (sessions.value.length > 0 && !data.some(s => s.id === currentSessionId.value)) {
        currentSessionId.value = sessions.value[0].id
        await loadMessages(sessions.value[0].id)
      }
    } catch (error) {
      if (scope !== revision) return
      console.error('Failed to load sessions:', error)
      sessions.value = []
    }
  }

  async function loadMessages(sessionId: string) {
    const scope = revision
    const snapshot = messages.value[sessionId]
    const snapshotVersion = messageVersions[sessionId] || 0
    try {
      const data: Message[] = []
      let before: number | undefined
      for (;;) {
        const page = await sessionApi.getMessages(sessionId, 500, before)
        if (scope !== revision) return
        data.unshift(...page)
        if (page.length < 500) break
        const next = page[0]?.sequence
        if (next == null || next <= 0 || next === before) break
        before = next
      }
      if (scope !== revision) return
      if (messages.value[sessionId] === snapshot && (messageVersions[sessionId] || 0) === snapshotVersion) {
        messages.value[sessionId] = data
      }
    } catch (error) {
      if (scope !== revision) return
      console.error('Failed to load messages:', error)
      if (messages.value[sessionId] === snapshot && (messageVersions[sessionId] || 0) === snapshotVersion) messages.value[sessionId] = []
    }
  }

  async function createSession(title = '新会话', session_type = 'chat') {
    const scope = revision
    try {
      const newSession = await sessionApi.create({ title, session_type })
      if (scope !== revision) return null
      sessions.value.unshift(newSession)
      currentSessionId.value = newSession.id
      messages.value[newSession.id] = []
      return newSession
    } catch (error) {
      console.error('Failed to create session:', error)
      return null
    }
  }

  async function selectSession(sessionId: string) {
    currentSessionId.value = sessionId
    if (!messages.value[sessionId]) {
      await loadMessages(sessionId)
    }
  }

  async function deleteSession(sessionId: string) {
    const scope = revision
    try {
      await sessionApi.delete(sessionId)
      if (scope !== revision) return
      const index = sessions.value.findIndex((s) => s.id === sessionId)
      if (index !== -1) {
        sessions.value.splice(index, 1)
        delete messages.value[sessionId]
        if (currentSessionId.value === sessionId) {
          currentSessionId.value = sessions.value[0]?.id || null
          if (currentSessionId.value) {
            await loadMessages(currentSessionId.value)
          }
        }
      }
    } catch (error) {
      console.error('Failed to delete session:', error)
    }
  }

  async function updateSessionTitle(sessionId: string, title: string) {
    const scope = revision
    try {
      const updated = await sessionApi.update(sessionId, { title })
      if (scope !== revision) return
      const session = sessions.value.find((s) => s.id === sessionId)
      if (session) {
        session.title = updated.title
      }
    } catch (error) {
      console.error('Failed to update session title:', error)
    }
  }

  function addMessage(sessionId: string, message: Message) {
    touchMessages(sessionId)
    if (!messages.value[sessionId]) {
      messages.value[sessionId] = []
    }
    messages.value[sessionId].push(message)

    // 更新会话标题
    const session = sessions.value.find((s) => s.id === sessionId)
    if (session) {
      if (messages.value[sessionId].length === 1 && message.role === 'user') {
        session.title = message.content.substring(0, 30) + (message.content.length > 30 ? '...' : '')
      }
      session.updated_at = new Date().toISOString()
    }
  }

  function updateMessageContent(sessionId: string, messageId: string, content: string) {
    touchMessages(sessionId)
    const sessionMessages = messages.value[sessionId]
    if (sessionMessages) {
      const message = sessionMessages.find((m) => m.id === messageId)
      if (message) {
        message.content = content
      }
    }
  }

  function appendMessageContent(sessionId: string, messageId: string, content: string) {
    touchMessages(sessionId)
    const sessionMessages = messages.value[sessionId]
    if (sessionMessages) {
      const message = sessionMessages.find((m) => m.id === messageId)
      if (message) {
        message.content += content
      }
    }
  }

  function appendReasoningContent(sessionId: string, messageId: string, content: string) {
    touchMessages(sessionId)
    const sessionMessages = messages.value[sessionId]
    if (sessionMessages) {
      const message = sessionMessages.find((m) => m.id === messageId)
      if (message) {
        message.reasoning_content = (message.reasoning_content || '') + content
      }
    }
  }

  // 经由 reactive 代理更新 metadata，确保不依赖后续正文追加也能触发重渲染
  function updateMessageMetadata(sessionId: string, messageId: string, partial: Record<string, any>) {
    touchMessages(sessionId)
    const sessionMessages = messages.value[sessionId]
    if (sessionMessages) {
      const message = sessionMessages.find((m) => m.id === messageId)
      if (message) {
        message.metadata = { ...(message.metadata || {}), ...partial }
      }
    }
  }

  async function sendMessageStream(
    sessionId: string,
    content: string,
    options?: {
      text_provider?: string
      model?: string
      temperature?: number
      max_tokens?: number
      use_rag?: boolean
    }
  ) {
    const scope = revision
    const controller = new AbortController()
    streams.add(controller)
    activeRequests.add(controller)
    // 读取用户设置并透传给后端：让设置页的 RAG/Temperature/最大输出长度真正生效
    const authStore = useAuthStore()
    const s = authStore.settings
    const streamOptions = {
      text_provider: s.text_provider || 'local',
      model: s.model || '',
      temperature: s.temperature ?? 0.7,
      max_tokens: s.max_tokens ?? 700,
      use_rag: s.use_rag ?? true,
      ...options,
    }

    const userMessage: Message = {
      id: localMessageId(),
      session_id: sessionId,
      role: 'user',
      content,
      reasoning_content: '',
      message_type: 'text',
      images: [],
      metadata: {},
      created_at: new Date().toISOString(),
    }
    addMessage(sessionId, userMessage)

    const assistantMessage: Message = {
      id: localMessageId(),
      session_id: sessionId,
      role: 'assistant',
      content: '',
      reasoning_content: '',
      message_type: 'text',
      images: [],
      metadata: {},
      created_at: new Date().toISOString(),
    }
    addMessage(sessionId, assistantMessage)
    isTyping.value = true

    try {
      for await (const data of chatApi.streamChat({
        session_id: sessionId,
        content,
        request_id: crypto.randomUUID(),
        ...streamOptions,
      }, controller.signal)) {
        if (scope !== revision) return
        if (data.type === 'done') {
          if (data.message_id) {
            const saved = messages.value[sessionId]?.find(m => m.id === assistantMessage.id)
            if (saved) { saved.id = data.message_id; touchMessages(sessionId) }
          }
          return
        } else if (data.type === 'error') {
          throw new Error(data.content || '模型服务调用失败')
        } else if (data.type === 'sources') {
          updateMessageMetadata(sessionId, assistantMessage.id, {
            retrieved_sources: data.sources,
            citations: data.citations || [],
          })
        } else {
          if (data.content) {
            appendMessageContent(sessionId, assistantMessage.id, data.content)
          }
          if (data.reasoning_content) {
            appendReasoningContent(sessionId, assistantMessage.id, data.reasoning_content)
          }
        }
      }
      if (scope === revision) {
        updateMessageMetadata(sessionId, assistantMessage.id, { interrupted: true })
        appendMessageContent(sessionId, assistantMessage.id, '\n\n[回答中断，请重试]')
      }
    } catch (error) {
      if (scope !== revision) return
      console.error('Stream error:', error)
      updateMessageMetadata(sessionId, assistantMessage.id, { interrupted: true })
      if (assistantMessage.content) appendMessageContent(sessionId, assistantMessage.id, '\n\n[回答中断，请重试]')
      else updateMessageContent(sessionId, assistantMessage.id, '对话出错，请重试')
    } finally {
      streams.delete(controller)
      if (scope === revision) {
        finishRequest(controller)
        if (!assistantMessage.content) {
          updateMessageContent(sessionId, assistantMessage.id, '未获取到回答，请重试。')
        }
      }
    }
  }

  async function sendVisionMessage(
    sessionId: string,
    file: File,
    prompt = '请识别图片中的农作物病虫害，并给出防治建议',
    vision_provider = 'tongyi'
  ) {
    const scope = revision
    const userMessage: Message = {
      id: localMessageId(),
      session_id: sessionId,
      role: 'user',
      // 图片由 images 字段单独渲染，正文只放用户真实输入，避免气泡里再叠一个「[图片]」
      content: prompt,
      reasoning_content: '',
      message_type: 'image',
      images: [URL.createObjectURL(file)],
      metadata: {},
      created_at: new Date().toISOString(),
    }
    addMessage(sessionId, userMessage)

    const assistantMessage: Message = {
      id: localMessageId(),
      session_id: sessionId,
      role: 'assistant',
      content: '',
      reasoning_content: '',
      message_type: 'text',
      images: [],
      metadata: {},
      created_at: new Date().toISOString(),
    }
    addMessage(sessionId, assistantMessage)
    const requestKey = {}
    activeRequests.add(requestKey)
    isTyping.value = true

    try {
      const response = await chatApi.visionUpload(sessionId, file, prompt, vision_provider)
      if (scope !== revision) return
      updateMessageContent(sessionId, assistantMessage.id, response.content)
      updateMessageMetadata(sessionId, assistantMessage.id, {
        image_analysis: response.image_analysis,
        quality: (response as any).quality,
        citations: (response as any).citations || [],
        confidence: (response as any).confidence,
        confidence_level: (response as any).confidence_level,
      })
      if (response.message_id) {
        const saved = messages.value[sessionId]?.find(m => m.id === assistantMessage.id)
        if (saved) saved.id = response.message_id
      }
    } catch (error) {
      if (scope !== revision) return
      console.error('Vision error:', error)
      updateMessageContent(sessionId, assistantMessage.id, '图片分析失败，请重试')
    } finally {
      if (scope === revision) finishRequest(requestKey)
    }
  }

  async function startDiagnosis(data: {
    session_id: string
    crop: string
    symptoms: string
    conditions?: string
    medications?: string
    images?: string[]
  }) {
    const scope = revision
    currentDiagnosis.value = null
    try {
      const response = await chatApi.startDiagnosis(data)
      if (scope !== revision) throw new DOMException('账号已切换', 'AbortError')
      currentDiagnosis.value = response
      return response
    } catch (error) {
      if (scope === revision) console.error('Diagnosis error:', error)
      throw error
    }
  }

  async function continueDiagnosis(diagnosis_id: string, user_response: string, skip = false) {
    const scope = revision
    try {
      const response = await chatApi.continueDiagnosis(diagnosis_id, user_response, skip)
      if (scope !== revision) throw new DOMException('账号已切换', 'AbortError')
      currentDiagnosis.value = response
      return response
    } catch (error) {
      console.error('Continue diagnosis error:', error)
      throw error
    }
  }

  async function exportSession(sessionId: string, format: 'markdown' | 'json' | 'txt' = 'markdown') {
    return await sessionApi.export(sessionId, format)
  }

  function clearCurrentDiagnosis() {
    currentDiagnosis.value = null
  }

  return {
    sessions,
    currentSessionId,
    messages,
    isTyping,
    currentDiagnosis,
    currentSession,
    currentMessages,
    loadSessions,
    loadMessages,
    createSession,
    selectSession,
    deleteSession,
    updateSessionTitle,
    addMessage,
    updateMessageContent,
    appendMessageContent,
    appendReasoningContent,
    sendMessageStream,
    sendVisionMessage,
    startDiagnosis,
    continueDiagnosis,
    exportSession,
    clearCurrentDiagnosis,
  }
})
