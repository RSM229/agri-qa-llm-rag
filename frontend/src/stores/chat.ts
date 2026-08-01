import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import type { Message, Session } from '@/types'
import { useAuthStore } from './auth'
import { sendMessageStream } from '@/api/chat'

export const useChatStore = defineStore('chat', () => {
  const sessions = ref<Session[]>([])
  const currentSessionId = ref<string | null>(null)
  const messages = ref<Record<string, Message[]>>({})
  const isTyping = ref(false)

  const currentSession = computed(() => {
    return sessions.value.find((s) => s.id === currentSessionId.value)
  })

  const currentMessages = computed(() => {
    return currentSessionId.value ? messages.value[currentSessionId.value] || [] : []
  })

  const getHeaders = () => {
    const authStore = useAuthStore()
    return {
      'Content-Type': 'application/json',
      'Authorization': `Bearer ${authStore.token}`,
    }
  }

  const loadSessions = async () => {
    try {
      const response = await fetch('/api/sessions', {
        headers: getHeaders(),
      })
      if (response.ok) {
        const data = await response.json()
        sessions.value = data.map((s: any) => ({
          id: s.id,
          title: s.title,
          createdAt: new Date(s.created_at),
          updatedAt: new Date(s.updated_at),
        }))
        if (sessions.value.length > 0 && !currentSessionId.value) {
          currentSessionId.value = sessions.value[0].id
          await loadMessages(sessions.value[0].id)
        }
      }
    } catch {
      sessions.value = []
    }
  }

  const loadMessages = async (sessionId: string) => {
    try {
      const response = await fetch(`/api/sessions/${sessionId}/messages`, {
        headers: getHeaders(),
      })
      if (response.ok) {
        const data = await response.json()
        messages.value[sessionId] = data.map((m: any) => ({
          id: m.id,
          role: m.role as 'user' | 'assistant',
          content: m.content,
          createdAt: new Date(m.created_at),
        }))
      }
    } catch {
      messages.value[sessionId] = []
    }
  }

  const createSession = async () => {
    try {
      const response = await fetch('/api/sessions', {
        method: 'POST',
        headers: getHeaders(),
        body: JSON.stringify({ title: '新会话' }),
      })
      if (response.ok) {
        const data = await response.json()
        const newSession: Session = {
          id: data.id,
          title: data.title,
          createdAt: new Date(data.created_at),
          updatedAt: new Date(data.updated_at),
        }
        sessions.value.unshift(newSession)
        currentSessionId.value = newSession.id
        messages.value[newSession.id] = []
        return newSession
      }
    } catch {}
    return null
  }

  const selectSession = async (sessionId: string) => {
    currentSessionId.value = sessionId
    if (!messages.value[sessionId]) {
      await loadMessages(sessionId)
    }
  }

  const deleteSession = async (sessionId: string) => {
    try {
      const response = await fetch(`/api/sessions/${sessionId}`, {
        method: 'DELETE',
        headers: getHeaders(),
      })
      if (response.ok) {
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
      }
    } catch {}
  }

  const updateSessionTitle = async (sessionId: string, title: string) => {
    try {
      const response = await fetch(`/api/sessions/${sessionId}/title`, {
        method: 'PATCH',
        headers: getHeaders(),
        body: JSON.stringify({ title }),
      })
      if (response.ok) {
        const session = sessions.value.find((s) => s.id === sessionId)
        if (session) {
          session.title = title
        }
      }
    } catch {}
  }

  const addMessage = (sessionId: string, message: Message) => {
    if (!messages.value[sessionId]) {
      messages.value[sessionId] = []
    }
    messages.value[sessionId].push(message)

    const session = sessions.value.find((s) => s.id === sessionId)
    if (session) {
      session.updatedAt = new Date()
      if (messages.value[sessionId].length === 1) {
        session.title = message.content.substring(0, 20) + (message.content.length > 20 ? '...' : '')
      }
    }
  }

  const updateMessageContent = (sessionId: string, messageId: string, content: string) => {
    const sessionMessages = messages.value[sessionId]
    if (sessionMessages) {
      const message = sessionMessages.find((m) => m.id === messageId)
      if (message) {
        message.content = content
      }
    }
  }

  const sendMessageStreamFn = async (sessionId: string, content: string) => {
    const userMessage: Message = {
      id: `msg-${Date.now()}`,
      role: 'user',
      content,
      createdAt: new Date(),
    }
    addMessage(sessionId, userMessage)

    const assistantMessage: Message = {
      id: `msg-${Date.now()}-assistant`,
      role: 'assistant',
      content: '',
      reasoningContent: '',
      createdAt: new Date(),
    }
    addMessage(sessionId, assistantMessage)
    isTyping.value = true

    try {
      for await (const chunk of sendMessageStream(sessionId, content)) {
        if (chunk.content) {
          assistantMessage.content += chunk.content
        }
        if (chunk.reasoning) {
          assistantMessage.reasoningContent += chunk.reasoning
        }
        if (chunk.done) {
          break
        }
      }
    } finally {
      isTyping.value = false
    }
  }

  return {
    sessions,
    currentSessionId,
    messages,
    isTyping,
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
    sendMessageStreamFn,
  }
})
