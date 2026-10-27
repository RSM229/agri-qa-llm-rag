import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { sessionApi, chatApi } from '@/api'
import { useAuthStore } from '@/stores/auth'
import type { Session, Message } from '@/types'

export const useChatStore = defineStore('chat', () => {
  const sessions = ref<Session[]>([])
  const currentSessionId = ref<string | null>(null)
  const messages = ref<Record<string, Message[]>>({})
  const isTyping = ref(false)
  const currentDiagnosis = ref<any>(null)

  const currentSession = computed(() => {
    return sessions.value.find((s) => s.id === currentSessionId.value) || null
  })

  const currentMessages = computed(() => {
    return currentSessionId.value ? messages.value[currentSessionId.value] || [] : []
  })

  async function loadSessions(session_type?: string) {
    try {
      const data = await sessionApi.list({ session_type })
      sessions.value = data
      if (sessions.value.length > 0 && !currentSessionId.value) {
        currentSessionId.value = sessions.value[0].id
        await loadMessages(sessions.value[0].id)
      }
    } catch (error) {
      console.error('Failed to load sessions:', error)
      sessions.value = []
    }
  }

  async function loadMessages(sessionId: string) {
    try {
      const data = await sessionApi.getMessages(sessionId)
      messages.value[sessionId] = data
    } catch (error) {
      console.error('Failed to load messages:', error)
      messages.value[sessionId] = []
    }
  }

  async function createSession(title = '新会话', session_type = 'chat') {
    try {
      const newSession = await sessionApi.create({ title, session_type })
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
    try {
      await sessionApi.delete(sessionId)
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
    try {
      const updated = await sessionApi.update(sessionId, { title })
      const session = sessions.value.find((s) => s.id === sessionId)
      if (session) {
        session.title = updated.title
      }
    } catch (error) {
      console.error('Failed to update session title:', error)
    }
  }

  function addMessage(sessionId: string, message: Message) {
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
    const sessionMessages = messages.value[sessionId]
    if (sessionMessages) {
      const message = sessionMessages.find((m) => m.id === messageId)
      if (message) {
        message.content = content
      }
    }
  }

  function appendMessageContent(sessionId: string, messageId: string, content: string) {
    const sessionMessages = messages.value[sessionId]
    if (sessionMessages) {
      const message = sessionMessages.find((m) => m.id === messageId)
      if (message) {
        message.content += content
      }
    }
  }

  function appendReasoningContent(sessionId: string, messageId: string, content: string) {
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
      id: `msg-${Date.now()}`,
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
      id: `msg-${Date.now()}-assistant`,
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
        ...streamOptions,
      })) {
        if (data.type === 'done') {
          isTyping.value = false
          return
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
    } catch (error) {
      console.error('Stream error:', error)
      const errorMsg = '对话出错，请重试'
      updateMessageContent(sessionId, assistantMessage.id, errorMsg)
    } finally {
      isTyping.value = false
      // 流已结束但正文仍为空（后端 done 无内容等），避免留下空气泡
      if (!assistantMessage.content) {
        updateMessageContent(sessionId, assistantMessage.id, '未获取到回答，请重试。')
      }
    }
  }

  async function sendVisionMessage(
    sessionId: string,
    file: File,
    prompt = '请识别图片中的农作物病虫害，并给出防治建议',
    vision_provider = 'tongyi'
  ) {
    const userMessage: Message = {
      id: `msg-${Date.now()}`,
      session_id: sessionId,
      role: 'user',
      content: `[图片] ${prompt}`,
      reasoning_content: '',
      message_type: 'image',
      images: [URL.createObjectURL(file)],
      metadata: {},
      created_at: new Date().toISOString(),
    }
    addMessage(sessionId, userMessage)

    const assistantMessage: Message = {
      id: `msg-${Date.now()}-assistant`,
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
      const response = await chatApi.visionUpload(sessionId, file, prompt, vision_provider)
      updateMessageContent(sessionId, assistantMessage.id, response.content)
      assistantMessage.metadata = {
        image_analysis: response.image_analysis,
        quality: (response as any).quality,
        citations: (response as any).citations || [],
        confidence: (response as any).confidence,
        confidence_level: (response as any).confidence_level,
      }
    } catch (error) {
      console.error('Vision error:', error)
      updateMessageContent(sessionId, assistantMessage.id, '图片分析失败，请重试')
    } finally {
      isTyping.value = false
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
    currentDiagnosis.value = null
    try {
      const response = await chatApi.startDiagnosis(data)
      currentDiagnosis.value = response
      return response
    } catch (error) {
      console.error('Diagnosis error:', error)
      throw error
    }
  }

  async function continueDiagnosis(diagnosis_id: string, user_response: string, skip = false) {
    try {
      const response = await chatApi.continueDiagnosis(diagnosis_id, user_response, skip)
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
