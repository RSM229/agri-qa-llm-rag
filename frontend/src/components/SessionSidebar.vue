<template>
  <aside class="session-sidebar">
    <div class="sidebar-header">
      <h2>AI赋农</h2>
    </div>

    <div class="session-list">
      <div
        v-for="session in sessions"
        :key="session.id"
        class="session-item"
        :class="{ active: session.id === currentSessionId }"
        @click="$emit('select-session', session.id)"
      >
        <el-icon class="session-icon"><ChatDotRound /></el-icon>
        <div class="session-info">
          <span class="session-title">{{ session.title }}</span>
          <span class="session-time">
            <el-icon class="time-icon"><Clock /></el-icon>
            {{ formatTime(session.updatedAt) }}
          </span>
        </div>
        <el-button
          type="text"
          size="small"
          class="delete-btn"
          @click.stop="$emit('delete-session', session.id)"
        >
          <el-icon><Delete /></el-icon>
        </el-button>
      </div>

      <div v-if="sessions.length === 0" class="empty-state">
        <el-icon class="empty-icon"><Message /></el-icon>
        <p>暂无会话</p>
        <el-button type="primary" size="small" @click="$emit('new-session')">
          创建第一个会话
        </el-button>
      </div>
    </div>
  </aside>
</template>

<script setup lang="ts">
import type { Session } from '@/types'
import { ChatDotRound, Delete, Message, Clock } from '@element-plus/icons-vue'

defineProps<{
  sessions: Session[]
  currentSessionId: string | null
}>()

defineEmits<{
  (e: 'new-session'): void
  (e: 'select-session', id: string): void
  (e: 'delete-session', id: string): void
}>()

const formatTime = (date: Date) => {
  const now = new Date()
  const diff = now.getTime() - new Date(date).getTime()
  const minutes = Math.floor(diff / 60000)
  const hours = Math.floor(diff / 3600000)
  const days = Math.floor(diff / 86400000)

  if (minutes < 1) return '刚刚'
  if (minutes < 60) return `${minutes}分钟前`
  if (hours < 24) return `${hours}小时前`
  if (days < 7) return `${days}天前`

  return new Date(date).toLocaleDateString('zh-CN')
}
</script>

<style scoped>
.session-sidebar {
  width: 280px;
  background: #fff;
  border-right: 1px solid #e8e8e8;
  display: flex;
  flex-direction: column;
}

.sidebar-header {
  padding: 16px;
  border-bottom: 1px solid #e8e8e8;
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.sidebar-header h2 {
  font-size: 18px;
  margin: 0;
  color: #10b981;
}

.session-list {
  flex: 1;
  overflow-y: auto;
  padding: 8px;
}

.session-item {
  display: flex;
  align-items: center;
  padding: 12px;
  border-radius: 8px;
  cursor: pointer;
  transition: background 0.2s;
}

.session-item:hover {
  background: #f5f7fa;
}

.session-item.active {
  background: #e8f5e9;
}

.session-icon {
  font-size: 18px;
  color: #10b981;
  margin-right: 10px;
}

.session-info {
  flex: 1;
  overflow: hidden;
}

.session-title {
  display: block;
  font-size: 14px;
  color: #333;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.session-time {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  color: #999;
}

.time-icon {
  font-size: 10px;
}

.delete-btn {
  color: #999;
  opacity: 0;
  transition: opacity 0.2s;
}

.session-item:hover .delete-btn {
  opacity: 1;
}

.empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 40px 20px;
  color: #999;
}

.empty-icon {
  font-size: 48px;
  margin-bottom: 16px;
}

.empty-state p {
  margin: 0 0 16px;
}
</style>
