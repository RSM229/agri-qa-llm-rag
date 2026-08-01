import { defineStore } from 'pinia'
import { ref } from 'vue'

export const useAuthStore = defineStore('auth', () => {
  const token = ref<string | null>(localStorage.getItem('token'))
  const username = ref<string>(localStorage.getItem('username') || '')

  const isLoggedIn = () => !!token.value

  const register = async (newUsername: string, newPassword: string): Promise<boolean> => {
    try {
      const response = await fetch('/api/auth/register', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ username: newUsername, password: newPassword }),
      })
      return response.ok
    } catch {
      return false
    }
  }

  const login = async (_username: string, _password: string): Promise<boolean> => {
    try {
      const response = await fetch('/api/auth/login', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/x-www-form-urlencoded',
        },
        body: new URLSearchParams({
          username: _username,
          password: _password,
        }),
      })
      if (!response.ok) return false

      const data = await response.json()
      token.value = data.access_token
      username.value = _username
      localStorage.setItem('token', data.access_token)
      localStorage.setItem('username', _username)
      return true
    } catch {
      return false
    }
  }

  const logout = () => {
    token.value = null
    username.value = ''
    localStorage.removeItem('token')
    localStorage.removeItem('username')
  }

  return {
    token,
    username,
    isLoggedIn,
    register,
    login,
    logout,
  }
})
