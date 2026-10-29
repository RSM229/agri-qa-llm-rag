import { defineStore } from 'pinia'
import { ref, computed, watch } from 'vue'
import { authApi } from '@/api'
import { ElMessage } from 'element-plus'
import type { User, ChatSettings } from '@/types'

const defaultSettings = (): ChatSettings => ({
  text_provider: 'local', model: 'qwen2.5:latest', temperature: 0.7,
  max_tokens: 700, auto_fallback: false,
})

export const useAuthStore = defineStore('auth', () => {
  // Remove legacy persistent credentials; fresh logins stay in memory.
  localStorage.removeItem('token')
  const token = ref<string | null>(null)
  const user = ref<User | null>(null)
  const settings = ref<ChatSettings>(defaultSettings())
  const sessionVersion = ref(0)
  let loginAttempt = 0
  watch(token, () => {
    sessionVersion.value++
    user.value = null
    settings.value = defaultSettings()
  }, { flush: 'sync' })

  const isLoggedIn = computed(() => !!token.value)
  const isAdmin = computed(() => user.value?.role === 'admin')
  const isExpert = computed(() => user.value?.role === 'expert' || user.value?.role === 'admin')
  const username = computed(() => user.value?.username || '')

  async function login(username: string, password: string) {
    const attempt = ++loginAttempt
    const response = await authApi.login(username, password)
    if (attempt !== loginAttempt) throw new DOMException('登录请求已取消', 'AbortError')
    token.value = response.access_token
    const valid = await fetchUser()
    if (!valid || attempt !== loginAttempt || token.value !== response.access_token) {
      throw new DOMException('登录请求已取消或失效', 'AbortError')
    }
    return true
  }

  async function register(data: { username: string; password: string; email?: string; invitation_code: string }) {
    await authApi.register(data)
    return await login(data.username, data.password)
  }

  async function fetchUser() {
    const version = sessionVersion.value
    try {
      const response = await authApi.getMe()
      if (version !== sessionVersion.value) return false
      user.value = response
    } catch (error: any) {
      if (version !== sessionVersion.value) return false
      if (error.response?.status === 401) return false
      throw error // Network/server failures do not invalidate an identity.
    }
    try {
      const response = await authApi.getSettings()
      if (version !== sessionVersion.value) return false
      settings.value = { ...defaultSettings(), ...response.settings }
    } catch (error: any) {
      if (version !== sessionVersion.value || error.response?.status === 401) return false
      // Keep authenticated identity and last known settings on temporary failures.
    }
    return version === sessionVersion.value
  }

  async function updateProfile(data: { avatar?: string; region?: string; crops?: string[] }) {
    const version = sessionVersion.value
    const response = await authApi.updateProfile(data)
    if (version === sessionVersion.value && user.value) {
      user.value = { ...user.value, ...response }
    }
  }

  async function changePassword(old_password: string, new_password: string) {
    await authApi.changePassword(old_password, new_password)
  }

  async function saveSettings(newSettings: Partial<ChatSettings>) {
    const version = sessionVersion.value
    const merged = { ...settings.value, ...newSettings }
    await authApi.updateSettings(merged)
    if (version === sessionVersion.value) settings.value = merged
  }

  function clearSession() {
    loginAttempt++
    token.value = null
    user.value = null
    settings.value = defaultSettings()
    localStorage.removeItem('token')
  }

  function invalidateSession(expectedToken: string | null) {
    if (!expectedToken || token.value !== expectedToken) return false
    clearSession()
    return true
  }

  async function logout() {
    const previous = token.value
    clearSession()
    if (!previous) return true
    try {
      await authApi.logout(previous)
      return true
    } catch (error: any) {
      if (error.response?.status === 401) return true
      ElMessage.warning('本机已退出，服务端撤销未确认；请重新登录并修改密码以撤销旧凭据')
      return false
    }
  }

  return {
    token,
    user,
    settings,
    sessionVersion,
    isLoggedIn,
    isAdmin,
    isExpert,
    username,
    login,
    register,
    fetchUser,
    updateProfile,
    changePassword,
    saveSettings,
    logout,
    invalidateSession,
  }
})
