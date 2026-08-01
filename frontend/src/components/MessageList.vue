<template>
  <div class="message-list" ref="listRef">
    <div v-for="message in messages" :key="message.id" class="message-item">
      <div class="message-bubble" :class="message.role">
        <div class="avatar">
          <el-avatar :size="36">
            <el-icon v-if="message.role === 'user'"><User /></el-icon>
            <el-icon v-else><ChatDotRound /></el-icon>
          </el-avatar>
        </div>
        <div class="content">
          <div class="role-label">{{ message.role === 'user' ? '用户' : 'AI助手' }}</div>
          <div class="text" v-html="formatContent(message.content)"></div>

          <div v-if="message.reasoningContent" class="reasoning-section">
            <el-button
              type="text"
              size="small"
              class="reasoning-toggle"
              @click="toggleReasoning(message.id)"
            >
              <el-icon><component :is="expandedReasoning.includes(message.id) ? ArrowDown : ArrowRight" /></el-icon>
              {{ expandedReasoning.includes(message.id) ? '收起思考过程' : '查看思考过程' }}
            </el-button>
            <div v-show="expandedReasoning.includes(message.id)" class="reasoning-content">
              <div v-html="formatContent(message.reasoningContent)"></div>
            </div>
          </div>

          <div class="message-footer">
            <span class="time">{{ formatTime(message.createdAt) }}</span>
            <el-button
              v-if="message.role === 'assistant'"
              type="text"
              size="small"
              class="speak-btn"
              :class="{ playing: speakingId === message.id }"
              @click="speakMessage(message)"
            >
              <el-icon><VideoPlay /></el-icon>
              {{ speakingId === message.id ? '停止' : '朗读' }}
            </el-button>
          </div>
        </div>
      </div>
    </div>

    <div v-if="isTyping" class="message-item">
      <div class="message-bubble assistant">
        <div class="avatar">
          <el-avatar :size="36">
            <el-icon><ChatDotRound /></el-icon>
          </el-avatar>
        </div>
        <div class="content">
          <div class="role-label">AI助手</div>
          <div class="typing-indicator">
            <span class="dot"></span>
            <span class="dot"></span>
            <span class="dot"></span>
          </div>
        </div>
      </div>
    </div>

    <div v-if="messages.length === 0 && !isTyping" class="empty-chat">
      <el-icon class="empty-icon"><MessageIcon /></el-icon>
      <h3>开始对话</h3>
      <p>发送消息开始与AI赋农助手交流</p>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, watch, nextTick } from 'vue'
import type { Message } from '@/types'
import { Message as MessageIcon, User, ChatDotRound, ArrowRight, ArrowDown, VideoPlay } from '@element-plus/icons-vue'
import { synthesizeAudio } from '@/api/chat'

const props = defineProps<{
  messages: Message[]
  isTyping: boolean
}>()

const listRef = ref<HTMLElement | null>(null)
const expandedReasoning = ref<string[]>([])
const speakingId = ref<string | null>(null)
const audioElement = ref<HTMLAudioElement | null>(null)
const isBrowserTTS = ref(false)

watch(
  () => [props.messages.length, props.isTyping],
  async () => {
    await nextTick()
    if (listRef.value) {
      listRef.value.scrollTop = listRef.value.scrollHeight
    }
  }
)

const formatTime = (date: Date) => {
  return new Date(date).toLocaleTimeString('zh-CN', {
    hour: '2-digit',
    minute: '2-digit',
  })
}

const formatContent = (content: string) => {
  return content
    .replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>')
    .replace(/\*(.*?)\*/g, '<em>$1</em>')
    .replace(/\n\n/g, '</p><p>')
    .replace(/\n/g, '<br>')
    .replace(/^(.*)$/, '<p>$1</p>')
    .replace(/^<p><\/p>$/, '')
}

const toggleReasoning = (messageId: string) => {
  const index = expandedReasoning.value.indexOf(messageId)
  if (index === -1) {
    expandedReasoning.value.push(messageId)
  } else {
    expandedReasoning.value.splice(index, 1)
  }
}

const speakMessage = async (message: Message) => {
  if (speakingId.value === message.id) {
    if (audioElement.value) {
      audioElement.value.pause()
      audioElement.value = null
    }
    if (isBrowserTTS.value) {
      speechSynthesis.cancel()
      isBrowserTTS.value = false
    }
    speakingId.value = null
    return
  }

  speakingId.value = message.id
  isBrowserTTS.value = false

  try {
    const result = await synthesizeAudio(message.content)
    if (result.success && result.url) {
      audioElement.value = new Audio(result.url)
      audioElement.value.onended = () => {
        speakingId.value = null
        audioElement.value = null
      }
      audioElement.value.onerror = () => {
        speakingId.value = null
        audioElement.value = null
      }
      audioElement.value.play()
    } else {
      const utterance = new SpeechSynthesisUtterance(message.content)
      utterance.lang = 'zh-CN'
      utterance.rate = 1
      utterance.onend = () => {
        speakingId.value = null
        isBrowserTTS.value = false
      }
      utterance.onerror = () => {
        speakingId.value = null
        isBrowserTTS.value = false
      }
      isBrowserTTS.value = true
      speechSynthesis.speak(utterance)
    }
  } catch (error) {
    console.error('语音播放失败:', error)
    speakingId.value = null
    isBrowserTTS.value = false
  }
}
</script>

<style scoped>
.message-list {
  flex: 1;
  overflow-y: auto;
  padding: 20px;
}

.message-item {
  margin-bottom: 20px;
}

.message-bubble {
  display: flex;
  gap: 12px;
}

.message-bubble.user {
  flex-direction: row-reverse;
}

.message-bubble.user .content {
  text-align: right;
}

.avatar {
  flex-shrink: 0;
}

.content {
  max-width: 70%;
}

.role-label {
  font-size: 12px;
  color: #999;
  margin-bottom: 4px;
}

.text {
  background: #fff;
  padding: 12px 16px;
  border-radius: 8px;
  font-size: 14px;
  line-height: 1.6;
  color: #333;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.08);
  white-space: pre-wrap;
  word-break: break-word;
}

.text p {
  margin: 0 0 8px;
}

.text p:last-child {
  margin-bottom: 0;
}

.text strong {
  color: #10b981;
  font-weight: 600;
}

.text em {
  font-style: italic;
}

.message-bubble.assistant .text {
  background: #e8f5e9;
  border-radius: 8px;
}

.message-bubble.user .text {
  background: #10b981;
  color: #fff;
}

.message-bubble.user .text strong {
  color: #fff;
}

.message-footer {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 8px;
}

.time {
  font-size: 12px;
  color: #999;
}

.speak-btn {
  font-size: 12px;
  color: #10b981;
  padding: 0;
}

.speak-btn:hover,
.speak-btn.playing {
  color: #059669;
}

.reasoning-section {
  margin-top: 8px;
}

.reasoning-toggle {
  font-size: 12px;
  color: #10b981;
  padding: 0;
}

.reasoning-toggle:hover {
  color: #059669;
}

.reasoning-content {
  background: #f5f5f5;
  padding: 12px 16px;
  border-radius: 8px;
  font-size: 13px;
  line-height: 1.6;
  color: #666;
  margin-top: 8px;
  border-left: 3px solid #10b981;
}

.reasoning-content p {
  margin: 0 0 6px;
}

.reasoning-content p:last-child {
  margin-bottom: 0;
}

.typing-indicator {
  display: flex;
  gap: 4px;
  padding: 12px 16px;
  background: #e8f5e9;
  border-radius: 8px;
}

.dot {
  width: 6px;
  height: 6px;
  background: #10b981;
  border-radius: 50%;
  animation: bounce 1.4s infinite ease-in-out;
}

.dot:nth-child(1) { animation-delay: -0.32s; }
.dot:nth-child(2) { animation-delay: -0.16s; }

@keyframes bounce {
  0%, 80%, 100% { transform: scale(0); }
  40% { transform: scale(1); }
}

.empty-chat {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  height: 100%;
  color: #999;
}

.empty-icon {
  font-size: 64px;
  margin-bottom: 16px;
  color: #d9d9d9;
}

.empty-chat h3 {
  font-size: 18px;
  margin: 0 0 8px;
  color: #666;
}

.empty-chat p {
  margin: 0;
}
</style>
