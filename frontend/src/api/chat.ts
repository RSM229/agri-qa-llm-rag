import type { Message } from '@/types'
import { useAuthStore } from '@/stores/auth'

interface ChatResponse {
  success: boolean
  content: string
}

export async function sendMessage(sessionId: string, messages: Message[]): Promise<ChatResponse> {
  const authStore = useAuthStore()
  const lastMessage = messages[messages.length - 1]

  try {
    const response = await fetch('/api/chat', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${authStore.token}`,
      },
      body: JSON.stringify({
        session_id: sessionId,
        content: lastMessage.content,
      }),
    })

    if (!response.ok) {
      throw new Error(`API 返回错误: ${response.status}`)
    }

    const data = await response.json()
    return {
      success: true,
      content: data.content,
    }
  } catch (error) {
    console.warn('后端 API 调用失败，使用本地模拟回复:', (error as Error).message)

    const mockResponses = [
      '收到您的问题，AI正在分析中...\n\n完整的AI对话功能需要启动后端服务后体验。',
      '您好！我是AI赋农助手，专注于农业病虫害智能问答。\n\n请问您遇到了什么农业问题？',
    ]

    return {
      success: true,
      content: mockResponses[Math.floor(Math.random() * mockResponses.length)],
    }
  }
}

export async function* sendMessageStream(
  sessionId: string,
  content: string,
  options?: {
    text_provider?: string
    model?: string
    temperature?: number
  },
): AsyncGenerator<{ content: string; reasoning?: string; done: boolean }, void, undefined> {
  const authStore = useAuthStore()

  try {
    const response = await fetch('/api/chat/stream', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${authStore.token}`,
      },
      body: JSON.stringify({
        session_id: sessionId,
        content,
        ...options,
      }),
    })

    if (!response.ok) {
      throw new Error(`API 返回错误: ${response.status}`)
    }

    const reader = response.body?.getReader()
    const decoder = new TextDecoder()
    let buffer = ''

    if (!reader) {
      yield { content: '流式响应不可用', reasoning: '', done: true }
      return
    }

    while (true) {
      const { done, value } = await reader.read()

      if (done) {
        break
      }

      buffer += decoder.decode(value, { stream: true })

      const lines = buffer.split('\n')
      buffer = lines.pop() || ''

      for (const line of lines) {
        const trimmed = line.trim()

        if (trimmed.startsWith('data: ')) {
          try {
            const data = JSON.parse(trimmed.slice(6))

            if (data.type === 'done') {
              yield { content: '', reasoning: '', done: true }
            } else {
              yield { content: data.content || '', reasoning: data.reasoning_content || '', done: false }
            }
          } catch {
            continue
          }
        }
      }
    }
  } catch (error) {
    console.warn('后端流式API调用失败:', (error as Error).message)

    const mockResponse = '您好！我是AI赋农助手，专注于农业病虫害智能问答。\n\n请问您遇到了什么农业问题？比如：\n- 病虫害防治\n- 施肥建议\n- 农药使用\n- 种植技术'

    for (let i = 0; i <= mockResponse.length; i += 3) {
      yield { content: mockResponse.slice(0, i), reasoning: '', done: false }
      await new Promise(resolve => setTimeout(resolve, 50))
    }

    yield { content: mockResponse, reasoning: '', done: true }
  }
}

export async function uploadImage(sessionId: string, imageFile: File): Promise<{ success: boolean; text: string }> {
  const authStore = useAuthStore()

  const formData = new FormData()
  formData.append('file', imageFile)
  formData.append('session_id', sessionId)

  try {
    const response = await fetch('/api/files/upload', {
      method: 'POST',
      headers: {
        'Authorization': `Bearer ${authStore.token}`,
      },
      body: formData,
    })

    const data = await response.json()
    return { success: data.success, text: data.text || '' }
  } catch (error) {
    console.warn('图片上传失败:', (error as Error).message)
    return { success: false, text: '' }
  }
}

export async function analyzeImage(sessionId: string, imageBase64: string): Promise<{ success: boolean; content: string; error?: string }> {
  const authStore = useAuthStore()

  try {
    const response = await fetch('/api/chat/vision', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${authStore.token}`,
      },
      body: JSON.stringify({
        session_id: sessionId,
        image_base64: imageBase64,
        prompt: '请识别图片中的农作物病虫害，并给出防治建议',
      }),
    })

    if (!response.ok) {
      const errorText = await response.text()
      console.error(`图片分析 HTTP ${response.status}:`, errorText)
      return { success: false, content: '', error: `HTTP ${response.status}` }
    }

    const data = await response.json()
    console.log('图片分析结果:', data)
    return { success: !!data.success, content: data.content || '', error: data.error }
  } catch (error) {
    console.error('图片分析异常:', error)
    return { success: false, content: '', error: (error as Error).message }
  }
}

export async function transcribeAudio(sessionId: string, audioBlob: Blob): Promise<{ success: boolean; text: string }> {
  const authStore = useAuthStore()

  const formData = new FormData()
  formData.append('file', audioBlob, 'audio.webm')
  formData.append('session_id', sessionId)

  try {
    const response = await fetch('/api/chat/audio/transcribe', {
      method: 'POST',
      headers: {
        'Authorization': `Bearer ${authStore.token}`,
      },
      body: formData,
    })

    const data = await response.json()
    return { success: data.success, text: data.text || '' }
  } catch (error) {
    console.warn('语音转写失败:', (error as Error).message)
    return { success: false, text: '' }
  }
}

export async function synthesizeAudio(text: string): Promise<{ success: boolean; url?: string }> {
  const authStore = useAuthStore()

  try {
    const response = await fetch('/api/chat/audio/synthesize', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${authStore.token}`,
      },
      body: JSON.stringify({ text }),
    })

    const data = await response.json()
    return { success: data.success, url: data.url }
  } catch (error) {
    console.warn('语音合成失败:', (error as Error).message)
    return { success: false }
  }
}