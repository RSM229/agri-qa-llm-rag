<template>
  <header class="app-topbar">
    <div class="topbar-left">
      <router-link to="/" class="topbar-brand">
        <div class="brand-logo">
          <AgriLogo :size="26" color="#fff" />
        </div>
        <div class="brand-text">
          <span class="brand-name">AI赋农</span>
          <span class="brand-sub">农业病虫害智能问答与辅助诊断服务平台</span>
        </div>
      </router-link>

      <nav class="topbar-nav">
        <router-link
          v-for="item in navItems"
          :key="item.path"
          :to="item.path"
          class="nav-item"
          :class="{ active: isActive(item.path) }"
        >
          <el-icon><component :is="item.icon" /></el-icon>
          <span>{{ item.label }}</span>
        </router-link>
        <router-link
          v-if="authStore.isExpert"
          to="/expert"
          class="nav-item"
          :class="{ active: isActive('/expert') }"
        >
          <el-icon><Checked /></el-icon>
          <span>专家工作台</span>
        </router-link>
        <router-link
          v-if="authStore.isAdmin"
          to="/admin"
          class="nav-item"
          :class="{ active: isActive('/admin') }"
        >
          <el-icon><Setting /></el-icon>
          <span>后台管理</span>
        </router-link>
      </nav>
    </div>

    <div class="topbar-right">
      <slot name="actions" />
      <el-tooltip content="通知与农事提醒" placement="bottom">
        <el-button circle text class="notice-button" @click="router.push('/notifications')">
          <el-icon><Bell /></el-icon>
        </el-button>
      </el-tooltip>
      <el-dropdown @command="handleCommand">
        <div class="user-trigger">
          <el-avatar :size="30" class="user-avatar" :src="authStore.user?.avatar">
            <el-icon v-if="!authStore.user?.avatar"><User /></el-icon>
          </el-avatar>
          <span class="username">{{ authStore.username }}</span>
          <el-icon class="caret"><ArrowDown /></el-icon>
        </div>
        <template #dropdown>
          <el-dropdown-menu>
            <el-dropdown-item command="settings">
              <el-icon><Setting /></el-icon> 个人设置
            </el-dropdown-item>
            <div class="dropdown-divider" role="separator" aria-hidden="true"></div>
            <el-dropdown-item command="logout">
              <el-icon><FullScreen /></el-icon> 退出登录
            </el-dropdown-item>
          </el-dropdown-menu>
        </template>
      </el-dropdown>
    </div>
  </header>
</template>

<script setup lang="ts">
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { ElMessage } from 'element-plus'
import {
  ChatDotRound, FirstAidKit, Reading, Clock, CollectionTag,
  Setting, User, ArrowDown, FullScreen, Checked, Bell,
} from '@element-plus/icons-vue'
import AgriLogo from '@/components/AgriLogo.vue'

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()

const navItems = [
  { path: '/', label: '问答首页', icon: ChatDotRound },
  { path: '/diagnosis', label: '智能诊断', icon: FirstAidKit },
  { path: '/knowledge', label: '知识库', icon: Reading },
  { path: '/cases', label: '案例库', icon: CollectionTag },
  { path: '/history', label: '历史记录', icon: Clock },
  { path: '/favorites', label: '我的收藏', icon: CollectionTag },
  { path: '/feedback', label: '我的反馈', icon: Checked },
  { path: '/learning', label: '持续改进', icon: Reading },
]

const isActive = (path: string) => {
  if (path === '/') return route.path === '/'
  return route.path.startsWith(path)
}

const handleCommand = (command: string) => {
  if (command === 'logout') {
    authStore.logout()
    ElMessage.success('已退出登录')
    router.push('/login')
  } else if (command === 'settings') {
    router.push('/settings')
  }
}
</script>

<style scoped>
.app-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 0 20px;
  height: 60px;
  background: linear-gradient(180deg, var(--ag-sidebar-from) 0%, var(--ag-sidebar-to) 100%);
  color: #fff;
  position: sticky;
  top: 0;
  z-index: 100;
  box-shadow: var(--ag-shadow-sm);
}

.topbar-left { display: flex; align-items: center; gap: 24px; min-width: 0; }

.topbar-brand { display: flex; align-items: center; gap: 10px; text-decoration: none; color: #fff; }
.topbar-brand:hover { text-decoration: none; }
.brand-logo {
  width: 40px; height: 40px; flex-shrink: 0;
  display: flex; align-items: center; justify-content: center;
  background: rgba(255,255,255,.15);
  border: 1px solid rgba(255,255,255,.22);
  border-radius: var(--ag-radius-sm);
}
.brand-text { display: flex; flex-direction: column; }
.brand-name { font-size: 16px; font-weight: 700; color: #fff; line-height: 1.2; }
.brand-sub { font-size: 11px; color: rgba(255,255,255,.72); }

.topbar-nav { display: flex; align-items: center; gap: 2px; }
.nav-item {
  display: flex; align-items: center; gap: 5px;
  padding: 8px 12px; border-radius: var(--ag-radius-sm);
  font-size: 13.5px; color: rgba(255,255,255,.85); text-decoration: none;
  transition: background .2s, color .2s;
}
.nav-item:hover { background: rgba(255,255,255,.14); color: #fff; text-decoration: none; }
.nav-item.active { background: rgba(255,255,255,.22); color: #fff; box-shadow: inset 0 -2px 0 var(--ag-accent); }

.topbar-right { display: flex; align-items: center; gap: 12px; }
.notice-button { color: #fff; font-size: 18px; }

.user-trigger {
  display: flex; align-items: center; gap: 6px; cursor: pointer;
  padding: 4px 8px; border-radius: var(--ag-radius-sm); transition: background .2s;
}
.user-trigger:hover { background: rgba(255,255,255,.14); }
.user-avatar { background: rgba(255,255,255,.2); color: #fff; border: 1px solid rgba(255,255,255,.3); }
.username { font-size: 13px; color: #fff; }
.caret { font-size: 12px; color: rgba(255,255,255,.8); }
.dropdown-divider { height: 1px; margin: 6px 0; background: var(--el-border-color-lighter); }

@media (max-width: 1024px) {
  .brand-sub { display: none; }
  .nav-item span { display: none; }
  .nav-item { padding: 8px 10px; }
  .username { display: none; }
}
@media (max-width: 640px) {
  .app-topbar { padding: 0 12px; height: 54px; }
  .topbar-left { gap: 8px; overflow: hidden; }
  .brand-text { display: none; }
  .topbar-nav { max-width: calc(100vw - 145px); overflow-x: auto; scrollbar-width: none; }
  .topbar-nav::-webkit-scrollbar { display: none; }
}
</style>
