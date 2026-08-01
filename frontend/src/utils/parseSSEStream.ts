export interface SSEChunk {
  type: 'message' | 'done'
  content: string
  reasoning_content: string
  message_id?: string
}

export async function parseSSEStream(
  response: Response,
  onChunk: (chunk: SSEChunk) => void
): Promise<void> {
  const reader = response.body?.getReader()
  if (!reader) return

  const decoder = new TextDecoder('utf-8')
  let buffer = ''

  while (true) {
    const { done, value } = await reader.read()
    if (done) break

    buffer += decoder.decode(value, { stream: true })
    const lines = buffer.split('\n')
    buffer = lines.pop() || ''

    for (const line of lines) {
      const trimmedLine = line.trim()
      if (!trimmedLine) continue

      if (trimmedLine.startsWith('data: ')) {
        const data = trimmedLine.slice(6)
        if (data === '[DONE]') {
          onChunk({ type: 'done', content: '', reasoning_content: '' })
          return
        }

        try {
          const parsed = JSON.parse(data)
          onChunk({
            type: parsed.type || 'message',
            content: parsed.content || '',
            reasoning_content: parsed.reasoning_content || '',
            message_id: parsed.message_id,
          })
        } catch {
          continue
        }
      }
    }
  }
}
