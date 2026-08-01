import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('@/views/LoginView.vue'),
    },
    {
      path: '/',
      name: 'chat',
      component: () => import('@/views/ChatView.vue'),
      meta: { requiresAuth: true },
    },
  ],
})

router.beforeEach(async (to, _from, next) => {
  const authStore = useAuthStore()
  
  if (to.meta.requiresAuth) {
    if (!authStore.isLoggedIn()) {
      next('/login')
      return
    }
    
    // 验证 token 是否有效
    try {
      const response = await fetch('/api/sessions', {
        headers: {
          'Authorization': `Bearer ${authStore.token}`,
        },
      })
      if (!response.ok) {
        authStore.logout()
        next('/login')
        return
      }
    } catch {
      authStore.logout()
      next('/login')
      return
    }
  }
  
  next()
})

export default router
