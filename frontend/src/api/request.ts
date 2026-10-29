import axios, { AxiosInstance, AxiosRequestConfig, InternalAxiosRequestConfig, AxiosError } from 'axios'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'

/**
 * 自定义 HTTP 客户端类型。
 * 响应拦截器已将 AxiosResponse 解包为 data,因此这里声明方法直接返回 Promise<T>。
 */
export interface HttpClient {
  get<T = any>(url: string, config?: AxiosRequestConfig): Promise<T>
  post<T = any>(url: string, data?: any, config?: AxiosRequestConfig): Promise<T>
  put<T = any>(url: string, data?: any, config?: AxiosRequestConfig): Promise<T>
  patch<T = any>(url: string, data?: any, config?: AxiosRequestConfig): Promise<T>
  delete<T = any>(url: string, config?: AxiosRequestConfig): Promise<T>
}

export function assertSecureTransport() {
  if (window.location.protocol !== 'https:' &&
      !['localhost', '127.0.0.1', '[::1]', '::1'].includes(window.location.hostname)) {
    throw new Error('请通过 HTTPS 访问后再登录或发送请求')
  }
}

export function handleUnauthorized(token: string | null) {
  const store = useAuthStore()
  if (!store.invalidateSession(token)) return
  const version = store.sessionVersion
  ElMessage.error('登录已过期，请重新登录')
  setTimeout(() => {
    if (version === store.sessionVersion) window.location.href = '/login'
  }, 1500)
}

// 创建 axios 实例
const instance: AxiosInstance = axios.create({
  baseURL: '/api',
  timeout: 60000,
  headers: {
    'Content-Type': 'application/json',
  },
})

// 请求拦截器 - 添加 token
instance.interceptors.request.use(
  (config: InternalAxiosRequestConfig) => {
    assertSecureTransport()
    const authStore = useAuthStore()
    const publicAuth = ['/auth/login', '/auth/register', '/auth/wx-login', '/auth/wx-config'].includes(config.url || '')
    if (publicAuth) delete config.headers.Authorization
    if (!publicAuth && authStore.token && !config.headers.Authorization) {
      config.headers.Authorization = `Bearer ${authStore.token}`
    }
    return config
  },
  (error: AxiosError) => Promise.reject(error)
)

// 响应拦截器 - 统一解包与错误处理
instance.interceptors.response.use(
  (response) => {
    // 文件下载直接返回 blob,其余解包 data
    return response.data
  },
  (error: AxiosError) => {
    const { response } = error

    if (response) {
      const { status, data } = response
      const message = (data as any)?.detail || (data as any)?.message || '请求失败'

      switch (status) {
        case 401: {
          const authorization = error.config?.headers?.Authorization
          handleUnauthorized(typeof authorization === 'string' && authorization.startsWith('Bearer ')
            ? authorization.slice(7) : null)
          break
        }
        case 403:
          ElMessage.error('权限不足')
          break
        case 404:
          ElMessage.error('资源不存在')
          break
        case 500:
          ElMessage.error('服务器内部错误')
          break
        default:
          ElMessage.error(message)
      }
    } else if (error.code === 'ECONNABORTED') {
      ElMessage.error('请求超时，请检查网络连接')
    } else {
      ElMessage.error('网络错误，请稍后重试')
    }

    return Promise.reject(error)
  }
)

const request = instance as unknown as HttpClient

export default request
