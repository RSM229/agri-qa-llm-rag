<template>
  <div class="chat-layout">
    <div class="main-content">
      <header class="chat-header">
        <div class="header-left">
          <el-button
            type="primary"
            circle
            size="small"
            class="header-btn"
            @click="handleNewSession"
          >
            <el-icon><Plus /></el-icon>
          </el-button>
          <el-icon class="logo-icon"><Cherry /></el-icon>
          <h3>AI赋农助手</h3>
        </div>
        <div class="user-info">
          <el-button
            type="primary"
            circle
            size="small"
            class="header-btn"
            :class="{ active: showSettings }"
            @click="showSettings = !showSettings"
          >
            <el-icon><Setting /></el-icon>
          </el-button>
          <el-dropdown @command="handleCommand">
            <div class="user-dropdown-trigger">
              <el-avatar :size="32">
                <el-icon><User /></el-icon>
              </el-avatar>
              <span>{{ authStore.username }}</span>
              <el-icon class="dropdown-arrow"><ArrowDown /></el-icon>
            </div>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="switch-user">
                  <el-icon><User /></el-icon>
                  切换用户
                </el-dropdown-item>
                <el-dropdown-divider />
                <el-dropdown-item command="logout">
                  <el-icon><FullScreen /></el-icon>
                  退出登录
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </header>

      <MessageList
        :messages="chatStore.currentMessages"
        :is-typing="chatStore.isTyping"
      />

      <ChatInput
        :session-id="chatStore.currentSessionId!"
      />
    </div>

    <transition name="slide">
      <SettingsPanel
        v-if="showSettings"
        @update-settings="handleUpdateSettings"
      />
    </transition>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useChatStore } from '@/stores/chat'
import { ElMessage } from 'element-plus'
import { Setting, Cherry, User, Plus, ArrowDown, FullScreen } from '@element-plus/icons-vue'
import MessageList from '@/components/MessageList.vue'
import ChatInput from '@/components/ChatInput.vue'
import SettingsPanel from '@/components/SettingsPanel.vue'

const router = useRouter()
const authStore = useAuthStore()
const chatStore = useChatStore()
const showSettings = ref(false)

onMounted(async () => {
  await chatStore.loadSessions()
  if (!chatStore.currentSessionId) {
    await chatStore.createSession()
  }
})

const handleNewSession = async () => {
  await chatStore.createSession()
}

const handleCommand = (command: string) => {
  if (command === 'logout') {
    authStore.logout()
    ElMessage.success('已退出登录')
    router.push('/login')
  } else if (command === 'switch-user') {
    authStore.logout()
    router.push('/login')
  }
}

const handleUpdateSettings = (_settings: unknown) => {
  ElMessage.info('设置已更新')
}
</script>

<style scoped>
.chat-layout {
  display: flex;
  height: 100vh;
  position: relative;
}

.main-content {
  flex: 1;
  display: flex;
  flex-direction: column;
  background: #f5f7fa;
}

.chat-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 16px 24px;
  background: white;
  border-bottom: 1px solid #e8e8e8;
}

.header-left {
  display: flex;
  align-items: center;
  gap: 10px;
}

.logo-icon {
  font-size: 24px;
  color: #10b981;
}

.chat-header h3 {
  font-size: 18px;
  margin: 0;
  color: #333;
}

.user-info {
  display: flex;
  align-items: center;
  gap: 10px;
}

.user-dropdown-trigger {
  display: flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
  padding: 4px 8px;
  border-radius: 8px;
  transition: background-color 0.2s;
}

.user-dropdown-trigger:hover {
  background-color: #f5f7fa;
}

.user-dropdown-trigger span {
  font-size: 14px;
  color: #666;
}

.dropdown-arrow {
  font-size: 12px;
  color: #999;
}

.dropdown-icon {
  font-size: 20px;
  color: #999;
  cursor: pointer;
}

.header-btn {
  padding: 6px;
  transition: all 0.3s ease;
}

.header-btn:hover {
  transform: translateY(-1px);
}

.header-btn.active {
  background-color: #059669;
}

.slide-enter-active,
.slide-leave-active {
  transition: transform 0.3s ease, opacity 0.3s ease;
}

.slide-enter-from,
.slide-leave-to {
  transform: translateX(100%);
  opacity: 0;
}
</style>
