export interface Message {
  id: string
  role: 'user' | 'assistant'
  content: string
  createdAt: Date
  images?: string[]
  reasoningContent?: string
}

export interface Session {
  id: string
  title: string
  createdAt: Date
  updatedAt: Date
}

export interface ChatSettings {
  model: string
  temperature: number
  maxTokens: number
}
