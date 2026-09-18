import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { authApi } from '@/api'
import type { User, ChatSettings } from '@/types'

export const useAuthStore = defineStore('auth', () => {
  const token = ref<string | null>(localStorage.getItem('token'))
  const user = ref<User | null>(null)
  const settings = ref<ChatSettings>({
    text_provider: 'deepseek',
    model: 'deepseek-chat',
    temperature: 0.7,
    max_tokens: 2048,
    auto_fallback: true,
  })

  const isLoggedIn = computed(() => !!token.value)
  const isAdmin = computed(() => user.value?.role === 'admin')
  const isExpert = computed(() => user.value?.role === 'expert' || user.value?.role === 'admin')
  const username = computed(() => user.value?.username || '')

  async function login(username: string, password: string) {
    const response = await authApi.login(username, password)
    token.value = response.access_token
    localStorage.setItem('token', response.access_token)
    await fetchUser()
    return true
  }

  async function register(data: { username: string; password: string; email?: string }) {
    await authApi.register(data)
    return await login(data.username, data.password)
  }

  async function fetchUser() {
    try {
      const response = await authApi.getMe()
      user.value = response
      // 加载用户设置
      const settingsResponse = await authApi.getSettings()
      if (settingsResponse.settings) {
        settings.value = { ...settings.value, ...settingsResponse.settings }
      }
      return true
    } catch {
      return false
    }
  }

  async function updateProfile(data: { avatar?: string; region?: string; crops?: string[] }) {
    const response = await authApi.updateProfile(data)
    if (user.value) {
      user.value = { ...user.value, ...response }
    }
  }

  async function changePassword(old_password: string, new_password: string) {
    await authApi.changePassword(old_password, new_password)
  }

  async function saveSettings(newSettings: Partial<ChatSettings>) {
    const merged = { ...settings.value, ...newSettings }
    await authApi.updateSettings(merged)
    settings.value = merged
  }

  function logout() {
    token.value = null
    user.value = null
    localStorage.removeItem('token')
  }

  // 初始化
  if (token.value) {
    fetchUser()
  }

  return {
    token,
    user,
    settings,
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
  }
})