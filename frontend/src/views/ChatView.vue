<template>
  <div class="chat-layout">
    <!-- 侧边栏 -->
    <aside
      class="session-sidebar"
      :class="{ open: sidebarOpen }"
    >
      <div class="sidebar-header">
        <div class="brand">
          <div class="brand-logo">
            <AgriLogo :size="26" color="#fff" />
          </div>
          <div class="brand-text">
            <h2>AI赋农</h2>
            <span>农业病虫害智能问答与辅助诊断服务平台</span>
          </div>
        </div>
        <el-button class="new-session-btn" circle size="small" @click="handleNewSession">
          <el-icon><Plus /></el-icon>
        </el-button>
      </div>

      <div class="sidebar-search">
        <el-input
          v-model="searchQuery"
          placeholder="搜索会话..."
          size="small"
          clearable
          :prefix-icon="Search"
        />
      </div>

      <div class="session-list">
        <div
          v-for="session in filteredSessions"
          :key="session.id"
          class="session-item"
          :class="{ active: session.id === chatStore.currentSessionId }"
          @click="handleSelectSession(session.id)"
          @dblclick="startRename(session)"
        >
          <el-icon class="session-icon"><ChatDotRound /></el-icon>
          <div class="session-info">
            <input
              v-if="renamingId === session.id"
              ref="renameInput"
              v-model="renameTitle"
              class="rename-input"
              @blur="finishRename(session)"
              @keyup.enter="finishRename(session)"
              @keyup.escape="cancelRename"
              @click.stop
            />
            <span v-else class="session-title">{{ session.title }}</span>
            <span class="session-time">{{ formatSessionTime(session.updated_at) }}</span>
          </div>
          <el-dropdown trigger="click" @command="(cmd: string) => handleSessionCommand(cmd, session)" @click.stop>
            <el-button type="text" size="small" class="more-btn">
              <el-icon><MoreFilled /></el-icon>
            </el-button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="rename">
                  <el-icon><Edit /></el-icon> 重命名
                </el-dropdown-item>
                <el-dropdown-item command="export">
                  <el-icon><Download /></el-icon> 导出对话
                </el-dropdown-item>
                <el-dropdown-item divided command="delete">
                  <el-icon><Delete /></el-icon> 删除
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>

        <div v-if="filteredSessions.length === 0" class="empty-state">
          <el-icon class="empty-icon"><ChatDotRound /></el-icon>
          <p>{{ searchQuery ? '无匹配会话' : '暂无会话' }}</p>
        </div>
      </div>

      <div class="sidebar-footer">
        <AgriLogo :size="14" color="rgba(255,255,255,.6)" />
        <span>科技助农 · 丰收有道</span>
      </div>
    </aside>

    <!-- 移动端遮罩 -->
    <div
      v-if="sidebarOpen"
      class="sidebar-overlay"
      @click="sidebarOpen = false"
    />

    <!-- 主内容区 -->
    <div class="main-content">
      <header class="chat-header">
        <div class="header-left">
          <el-button
            text circle size="small"
            class="sidebar-toggle"
            @click="sidebarOpen = !sidebarOpen"
          >
            <el-icon><Operation /></el-icon>
          </el-button>
          <div class="header-logo">
            <AgriLogo :size="24" color="var(--ag-primary)" />
          </div>
          <h3>{{ chatStore.currentSession?.title || 'AI赋农' }}</h3>
        </div>
        <div class="header-right">
          <el-button text size="small" class="nav-btn" @click="router.push('/learning')">持续改进</el-button>
          <el-button
            type="text"
            size="small"
            class="nav-btn"
            @click="goToDiagnosis"
          >
            <el-icon><FirstAidKit /></el-icon>
            智能诊断
          </el-button>
          <el-button
            type="text"
            size="small"
            class="nav-btn"
            @click="goToFavorites"
          >
            <el-icon><CollectionTag /></el-icon>
            我的收藏
          </el-button>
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
              <el-avatar :size="32" class="user-avatar">
                <el-icon><User /></el-icon>
              </el-avatar>
              <span class="username-text">{{ authStore.username }}</span>
              <el-icon class="dropdown-arrow"><ArrowDown /></el-icon>
            </div>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="profile">
                  <el-icon><User /></el-icon>
                  个人中心
                </el-dropdown-item>
                <div class="dropdown-divider" role="separator" aria-hidden="true"></div>
                <el-dropdown-item command="logout">
                  <el-icon><FullScreen /></el-icon>
                  退出登录
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </header>

      <!-- 消息列表 -->
      <MessageList
        :messages="chatStore.currentMessages"
        :is-typing="chatStore.isTyping"
        @feedback="handleFeedback"
      />

      <!-- 欢迎区域 -->
      <div v-if="chatStore.currentMessages.length === 0 && !chatStore.isTyping" class="welcome-area">
        <div class="welcome-card">
          <div class="welcome-logo">
            <AgriLogo :size="64" color="var(--ag-primary)" />
          </div>
          <h2>您好，我是AI赋农小助手</h2>
          <p>描述症状、上传图片或语音提问，我来帮您诊断病虫害并给出防治方案</p>

          <div class="quick-actions">
            <div class="quick-btn" @click="handleQuickAction('text')">
              <div class="quick-icon"><el-icon><ChatDotRound /></el-icon></div>
              <div class="quick-text">
                <strong>文字提问</strong>
                <span>描述作物症状，获取防治方案</span>
              </div>
            </div>
            <div class="quick-btn" @click="handleQuickAction('image')">
              <div class="quick-icon"><el-icon><Camera /></el-icon></div>
              <div class="quick-text">
                <strong>拍照识别</strong>
                <span>上传作物图片，AI 智能诊断</span>
              </div>
            </div>
            <div class="quick-btn" @click="handleQuickAction('voice')">
              <div class="quick-icon"><el-icon><Microphone /></el-icon></div>
              <div class="quick-text">
                <strong>语音提问</strong>
                <span>支持普通话、粤语</span>
              </div>
            </div>
          </div>

          <div class="common-questions">
            <p class="section-label">常见问题</p>
            <div class="question-tags">
              <el-tag
                v-for="q in commonQuestions"
                :key="q"
                class="question-tag"
                @click="handleQuickQuestion(q)"
              >{{ q }}</el-tag>
            </div>
          </div>
        </div>
      </div>

      <!-- 输入区域 -->
      <ChatInput
        :session-id="chatStore.currentSessionId!"
      />

      <!-- 设置面板 -->
      <transition name="slide">
        <SettingsPanel
          v-if="showSettings"
          @update-settings="handleUpdateSettings"
        />
      </transition>
    </div>

    <!-- 反馈对话框 -->
    <el-dialog v-model="feedbackVisible" title="评价本次回答" width="420px">
      <div class="feedback-dialog">
        <div class="feedback-rating">
          <el-button
            :type="feedbackForm.rating >= 4 ? 'success' : 'default'"
            @click="feedbackForm.rating = 5"
          >👍 有帮助</el-button>
          <el-button
            :type="feedbackForm.rating <= 2 ? 'danger' : 'default'"
            @click="feedbackForm.rating = 1"
          >👎 没帮助</el-button>
        </div>
        <el-select v-model="feedbackForm.category" placeholder="反馈类型" style="width: 100%; margin-top: 12px">
          <el-option label="回答准确" value="accuracy" />
          <el-option label="信息不完整" value="completeness" />
          <el-option label="与问题无关" value="relevance" />
          <el-option label="病虫害判断错误" value="judgement_error" />
          <el-option label="内容过时" value="outdated" />
          <el-option label="其他" value="helpfulness" />
        </el-select>
        <el-input
          v-model="feedbackForm.comment"
          type="textarea"
          :rows="3"
          placeholder="补充说明（选填）"
          style="margin-top: 12px"
        />
        <el-checkbox v-model="feedbackForm.learningConsent" style="margin-top: 12px; height: auto; white-space: normal">
          同意将本次问题、回答及纠错说明提供专家审核，并在脱敏后用于知识或训练材料改进。
        </el-checkbox>
        <p><router-link to="/learning">管理学习材料及撤回授权</router-link></p>
      </div>
      <template #footer>
        <el-button @click="feedbackVisible = false">取消</el-button>
        <el-button type="primary" :loading="feedbackSubmitting" @click="submitFeedback">提交</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref, computed, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useChatStore } from '@/stores/chat'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  Setting, User, Plus, ArrowDown, FullScreen,
  ChatDotRound, Delete, Operation, Search, MoreFilled, Edit, Download,
  FirstAidKit, CollectionTag, Camera, Microphone
} from '@element-plus/icons-vue'
import type { Session } from '@/types'
import { feedbackApi, learningApi } from '@/api'
import MessageList from '@/components/MessageList.vue'
import ChatInput from '@/components/ChatInput.vue'
import SettingsPanel from '@/components/SettingsPanel.vue'
import AgriLogo from '@/components/AgriLogo.vue'

const router = useRouter()
const authStore = useAuthStore()
const chatStore = useChatStore()
const showSettings = ref(false)
const sidebarOpen = ref(false)
const searchQuery = ref('')
const renamingId = ref<string | null>(null)
const renameTitle = ref('')
const renameInput = ref<HTMLInputElement | null>(null)

const feedbackVisible = ref(false)
const feedbackSubmitting = ref(false)
const feedbackMessageId = ref<string | null>(null)
const feedbackForm = ref({ rating: 5, category: 'accuracy', comment: '', learningConsent: false })

const commonQuestions = [
  '番茄叶子发黄怎么办？',
  '水稻稻飞虱如何防治？',
  '柑橘黄龙病能治好吗？',
  '荔枝蒂蛀虫用什么药？',
  '辣椒疫病怎么预防？',
  '香蕉叶斑病如何处理？',
]

const filteredSessions = computed(() => {
  if (!searchQuery.value) return chatStore.sessions
  const q = searchQuery.value.toLowerCase()
  return chatStore.sessions.filter(s => s.title.toLowerCase().includes(q))
})

onMounted(async () => {
  await chatStore.loadSessions()
  if (!chatStore.currentSessionId) {
    await chatStore.createSession()
  }
})

const handleNewSession = async () => {
  await chatStore.createSession()
  sidebarOpen.value = false
}

const handleSelectSession = async (sessionId: string) => {
  await chatStore.selectSession(sessionId)
  sidebarOpen.value = false
}

const handleSessionCommand = async (cmd: string, session: Session) => {
  if (cmd === 'rename') {
    startRename(session)
  } else if (cmd === 'delete') {
    try {
      await ElMessageBox.confirm('确定删除该会话吗？', '提示', {
        confirmButtonText: '确定',
        cancelButtonText: '取消',
        type: 'warning',
      })
      await chatStore.deleteSession(session.id)
      ElMessage.success('会话已删除')
    } catch {}
  } else if (cmd === 'export') {
    exportSession(session)
  }
}

const startRename = (session: Session) => {
  renamingId.value = session.id
  renameTitle.value = session.title
  nextTick(() => {
    const inputs = document.querySelectorAll('.rename-input') as NodeListOf<HTMLInputElement>
    inputs.forEach(input => input.focus())
  })
}

const finishRename = async (session: Session) => {
  if (renameTitle.value.trim() && renameTitle.value !== session.title) {
    await chatStore.updateSessionTitle(session.id, renameTitle.value.trim())
  }
  renamingId.value = null
}

const cancelRename = () => {
  renamingId.value = null
}

const exportSession = async (session: Session) => {
  try {
    const result = await chatStore.exportSession(session.id, 'markdown')
    const blob = new Blob([result.content], { type: 'text/markdown;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${result.filename}`
    a.click()
    URL.revokeObjectURL(url)
    ElMessage.success('对话已导出')
  } catch {
    ElMessage.error('导出失败')
  }
}

const formatSessionTime = (dateStr: string) => {
  const now = new Date()
  const diff = now.getTime() - new Date(dateStr).getTime()
  const minutes = Math.floor(diff / 60000)
  const hours = Math.floor(diff / 3600000)
  const days = Math.floor(diff / 86400000)

  if (minutes < 1) return '刚刚'
  if (minutes < 60) return `${minutes}分钟前`
  if (hours < 24) return `${hours}小时前`
  if (days < 7) return `${days}天前`
  return new Date(dateStr).toLocaleDateString('zh-CN')
}

const handleCommand = (command: string) => {
  if (command === 'logout') {
    authStore.logout()
    ElMessage.success('已退出登录')
    router.push('/login')
  } else if (command === 'profile') {
    router.push('/settings')
  }
}

const handleUpdateSettings = (_settings: any) => {
  ElMessage.info('设置已更新')
}

const handleQuickAction = (action: string) => {
  if (action === 'image') {
    const input = document.querySelector('.chat-input input[type="file"]') as HTMLInputElement
    if (input) input.click()
  } else if (action === 'voice') {
    const btn = document.querySelector('.chat-input .voice-btn') as HTMLButtonElement
    if (btn) btn.click()
  } else if (action === 'text') {
    const textarea = document.querySelector('.chat-input textarea') as HTMLTextAreaElement
    if (textarea) textarea.focus()
  }
}

const handleQuickQuestion = (question: string) => {
  if (chatStore.currentSessionId) {
    chatStore.sendMessageStream(chatStore.currentSessionId, question)
  }
}

const handleFeedback = (messageId: string) => {
  feedbackMessageId.value = messageId
  feedbackForm.value = { rating: 5, category: 'accuracy', comment: '', learningConsent: false }
  feedbackVisible.value = true
}

const submitFeedback = async () => {
  if (feedbackSubmitting.value) return
  feedbackSubmitting.value = true
  try {
    const saved = await feedbackApi.create({
      message_id: feedbackMessageId.value || undefined,
      session_id: chatStore.currentSessionId || undefined,
      rating: feedbackForm.value.rating,
      category: feedbackForm.value.category,
      comment: feedbackForm.value.comment,
    })
    if (feedbackForm.value.learningConsent) {
      const index = chatStore.currentMessages.findIndex(item => item.id === feedbackMessageId.value)
      const original = index >= 0 ? chatStore.currentMessages[index] : undefined
      const question = chatStore.currentMessages.slice(0, Math.max(0, index)).reverse().find(item => item.role === 'user')
      try {
        await learningApi.submit({ kind: 'text', consent: true, feedback_id: saved.feedback.id,
          question: (question?.content || '本次回答纠错').slice(0, 4000),
          proposed_answer: `原回答（待核实）：${original?.content || ''}\n用户纠错说明：${feedbackForm.value.comment}`.slice(0, 10000) })
        ElMessage.success('反馈已提交，改进材料待专家审核')
      } catch {
        ElMessage.warning('反馈已保存；学习材料未提交，可到持续改进中心关联这条反馈后重试')
      }
    } else ElMessage.success('感谢您的反馈')
    feedbackVisible.value = false
  } catch {
    ElMessage.error('反馈提交失败')
  } finally {
    feedbackSubmitting.value = false
  }
}

const goToDiagnosis = () => {
  router.push('/diagnosis')
}

const goToFavorites = () => {
  router.push('/favorites')
}
</script>

<style scoped>
.chat-layout {
  display: flex;
  height: 100vh;
  position: relative;
  overflow: hidden;
}

/* ================= 侧边栏(深绿) ================= */
.session-sidebar {
  width: 288px;
  background: linear-gradient(180deg, var(--ag-sidebar-from) 0%, var(--ag-sidebar-to) 100%);
  display: flex;
  flex-direction: column;
  flex-shrink: 0;
  z-index: 100;
  color: #fff;
}

.sidebar-header {
  padding: 16px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  border-bottom: 1px solid rgba(255,255,255,.12);
}
.brand { display: flex; align-items: center; gap: 10px; }
.brand-logo {
  width: 42px; height: 42px; flex-shrink: 0;
  display: flex; align-items: center; justify-content: center;
  background: rgba(255,255,255,.15);
  border: 1px solid rgba(255,255,255,.22);
  border-radius: var(--ag-radius-sm);
}
.brand-text h2 { font-size: 16px; font-weight: 700; margin: 0; color: #fff; }
.brand-text span { font-size: 11.5px; color: rgba(255,255,255,.75); }

.new-session-btn {
  background: rgba(255,255,255,.16);
  border: 1px solid rgba(255,255,255,.25);
  color: #fff;
}
.new-session-btn:hover { background: rgba(255,255,255,.28); border-color: rgba(255,255,255,.4); color: #fff; }

.sidebar-search { padding: 10px 12px; }
.sidebar-search :deep(.el-input__wrapper) {
  background: rgba(255,255,255,.14);
  box-shadow: none;
  border: 1px solid rgba(255,255,255,.18);
}
.sidebar-search :deep(.el-input__inner) { color: #fff; }
.sidebar-search :deep(.el-input__inner::placeholder) { color: rgba(255,255,255,.6); }
.sidebar-search :deep(.el-input__prefix) { color: rgba(255,255,255,.7); }

.session-list {
  flex: 1;
  overflow-y: auto;
  padding: 6px 10px;
}
.session-list::-webkit-scrollbar-thumb { background: rgba(255,255,255,.2); }

.session-item {
  display: flex;
  align-items: center;
  padding: 9px 10px;
  border-radius: var(--ag-radius-sm);
  cursor: pointer;
  transition: background 0.2s;
  color: rgba(255,255,255,.92);
}
.session-item:hover { background: rgba(255,255,255,.12); }
.session-item.active { background: rgba(255,255,255,.2); box-shadow: inset 2px 0 0 var(--ag-accent); }

.session-icon { font-size: 16px; color: rgba(255,255,255,.8); margin-right: 8px; flex-shrink: 0; }
.session-info { flex: 1; overflow: hidden; min-width: 0; }
.session-title {
  display: block; font-size: 13px; color: #fff;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.session-time { font-size: 11px; color: rgba(255,255,255,.6); }

.rename-input {
  width: 100%; font-size: 13px;
  border: 1px solid var(--ag-accent); border-radius: 4px;
  padding: 2px 6px; outline: none; color: var(--ag-text);
}

.more-btn { color: rgba(255,255,255,.7); opacity: 0; transition: opacity 0.2s; }
.session-item:hover .more-btn { opacity: 1; }

.empty-state {
  display: flex; flex-direction: column; align-items: center;
  padding: 40px 16px; color: rgba(255,255,255,.7);
}
.empty-icon { font-size: 36px; margin-bottom: 8px; }
.empty-state p { margin: 0; font-size: 13px; }

.sidebar-footer {
  display: flex; align-items: center; justify-content: center; gap: 6px;
  padding: 12px; font-size: 11.5px; color: rgba(255,255,255,.6);
  border-top: 1px solid rgba(255,255,255,.12);
}

.sidebar-overlay { display: none; }

/* ================= 主内容区 ================= */
.main-content {
  flex: 1;
  display: flex;
  flex-direction: column;
  background: var(--ag-bg);
  min-width: 0;
}

.chat-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 12px 20px;
  background: var(--ag-surface);
  border-bottom: 1px solid var(--ag-border);
  flex-shrink: 0;
}

.header-left { display: flex; align-items: center; gap: 10px; }
.sidebar-toggle { display: none; font-size: 20px; color: var(--ag-text-2); }
.header-logo { display: flex; align-items: center; }
.chat-header h3 { font-size: 16px; margin: 0; color: var(--ag-text); font-weight: 600; }

.header-right { display: flex; align-items: center; gap: 8px; }
.nav-btn { color: var(--ag-text-2); font-weight: 500; }
.nav-btn:hover { color: var(--ag-primary); }

.user-dropdown-trigger {
  display: flex; align-items: center; gap: 6px;
  cursor: pointer; padding: 4px 8px;
  border-radius: var(--ag-radius-sm); transition: background-color 0.2s;
}
.user-dropdown-trigger:hover { background-color: var(--ag-primary-bg); }
.user-avatar { background: var(--ag-primary); color: #fff; }
.username-text { font-size: 13px; color: var(--ag-text-2); }
.dropdown-arrow { font-size: 12px; color: var(--ag-text-3); }
.dropdown-divider { height: 1px; margin: 6px 0; background: var(--el-border-color-lighter); }

.header-btn { padding: 6px; transition: all 0.3s ease; }
.header-btn:hover { transform: translateY(-1px); }
.header-btn.active { background-color: var(--ag-primary-dark); }

.slide-enter-active,
.slide-leave-active { transition: transform 0.3s ease, opacity 0.3s ease; }
.slide-enter-from,
.slide-leave-to { transform: translateX(100%); opacity: 0; }

/* ================= 欢迎区 ================= */
.welcome-area {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
}
.welcome-card { text-align: center; max-width: 560px; width: 100%; }
.welcome-logo {
  width: 96px; height: 96px; margin: 0 auto 16px;
  display: flex; align-items: center; justify-content: center;
  background: var(--ag-primary-soft);
  border: 1px solid var(--ag-border);
  border-radius: 50%;
}
.welcome-card h2 { font-size: 22px; color: var(--ag-text); margin: 0 0 8px; font-weight: 700; }
.welcome-card > p { font-size: 15px; color: var(--ag-text-2); margin: 0 0 28px; }

.quick-actions { display: flex; gap: 12px; margin-bottom: 28px; }
.quick-btn {
  flex: 1; display: flex; align-items: center; gap: 10px;
  padding: 14px 12px; background: var(--ag-surface); border: 1px solid var(--ag-border);
  border-radius: var(--ag-radius); cursor: pointer; transition: all 0.2s; text-align: left;
}
.quick-btn:hover { border-color: var(--ag-primary); box-shadow: var(--ag-shadow); transform: translateY(-2px); }
.quick-icon { font-size: 28px; flex-shrink: 0; }
.quick-text strong { display: block; font-size: 14px; color: var(--ag-text); margin-bottom: 2px; }
.quick-text span { font-size: 12px; color: var(--ag-text-3); }

.common-questions { text-align: left; }
.section-label { font-size: 13px; color: var(--ag-text-3); margin: 0 0 10px; }
.question-tags { display: flex; flex-wrap: wrap; gap: 8px; }
.question-tag { cursor: pointer; transition: all 0.2s; font-size: 13px; }
.question-tag:hover { background: var(--ag-primary); color: #fff; border-color: var(--ag-primary); }

/* ================= 响应式 ================= */
@media (max-width: 900px) {
  .session-sidebar {
    position: absolute; left: 0; top: 0; bottom: 0;
    transform: translateX(-100%);
    transition: transform 0.25s ease;
    box-shadow: none;
  }
  .session-sidebar.open { transform: translateX(0); box-shadow: 4px 0 20px rgba(0,0,0,0.2); }
  .sidebar-overlay { display: block; position: absolute; inset: 0; background: rgba(0,0,0,0.3); z-index: 99; }
  .sidebar-toggle { display: flex; }
  .username-text { display: none; }
  .nav-btn span { display: none; }
}

@media (max-width: 600px) {
  .chat-header { padding: 10px 14px; }
  .chat-header h3 { font-size: 15px; }
  .quick-actions { flex-direction: column; }
  .welcome-card h2 { font-size: 18px; }
}

.feedback-dialog .feedback-rating { display: flex; gap: 12px; }
.feedback-dialog .feedback-rating .el-button { flex: 1; }
</style>
