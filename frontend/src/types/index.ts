export interface User {
  can_use_functions?: boolean
  login_method?: string
  id: string
  username: string
  email?: string
  phone?: string
  phone_verified?: boolean
  role: string
  avatar?: string
  region?: string
  crops: string[]
  created_at: string
}

export interface Session {
  id: string
  title: string
  session_type: string
  status: string
  created_at: string
  updated_at: string
}

export interface Message {
  sequence?: number | null
  id: string
  session_id: string
  role: 'user' | 'assistant' | 'system'
  content: string
  reasoning_content?: string
  message_type: 'text' | 'image' | 'audio' | 'diagnosis'
  images: string[]
  metadata: Record<string, any>
  created_at: string
}

export interface Knowledge {
  id: string
  title: string
  content: string
  category: string
  crop: string
  pest_disease: string
  source: string
  source_url: string
  author: string
  status: string
  version: number
  view_count: number
  created_by: string
  created_at: string
  updated_at: string
}

export interface Diagnosis {
  version: number
  conditions?: string
  medications?: string
  id: string
  session_id: string
  user_id: string
  crop: string
  symptoms: string[]
  images: string[]
  image_analysis: Record<string, any>
  candidate_diseases: Array<{
    name: string
    confidence: number
    source: string
  }>
  final_diagnosis: string
  confidence: number
  treatment_advice: string
  prevention_advice: string
  status: string
  expert_reviewed: boolean
  expert_notes?: string
  created_at: string
  updated_at: string
}

export interface Citation {
  index: number
  id?: string
  title: string
  source: string
  crop?: string
  pest_disease?: string
  score: number
  text: string
}

export interface Favorite {
  id: string
  item_type: 'message' | 'knowledge' | 'diagnosis'
  item_id?: string
  title: string
  content: string
  metadata: Record<string, any>
  created_at: string
}

export interface Feedback {
  id: string
  message_id?: string
  session_id?: string
  rating: number
  category: string
  comment?: string
  created_at: string
  updated_at?: string
  status?: 'submitted' | 'reviewing' | 'resolved'
  reply?: string
}

export interface CaseRecord {
  id: string
  source_diagnosis_id?: string | null
  question: string
  crop: string
  symptoms: string[]
  images: string[]
  ai_diagnosis: string
  expert_diagnosis: string
  final_result: string
  treatment_result: string
  status: string
  created_at: string
  updated_at?: string
  source_title?: string
  source_url?: string
  source_kind?: string
}

export interface ChatSettings {
  text_provider: string
  model: string
  temperature: number
  max_tokens: number
  auto_fallback: boolean
  use_rag?: boolean
}

export interface ApiResponse<T = any> {
  success: boolean
  data?: T
  error?: string
  message?: string
}

export interface PaginatedResponse<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}
