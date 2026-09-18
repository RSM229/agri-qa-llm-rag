<template>
  <div class="history-page">
    <AppTopbar />
    <div class="page-body">
      <div class="page-header">
        <h1><el-icon><Clock /></el-icon> 历史记录</h1>
        <p>查看和管理您的历史对话与诊断记录</p>
      </div>

    <el-tabs v-model="activeTab" @tab-click="handleTabChange">
      <el-tab-pane label="对话记录" name="chat">
        <el-card>
          <div v-if="chatLoading" class="loading-state">
            <el-icon class="loading-icon"><Loading /></el-icon> 加载中...
          </div>
          <div v-else-if="chatSessions.length === 0" class="empty-state">
            <el-icon class="empty-icon"><ChatDotRound /></el-icon>
            <p>暂无对话记录</p>
          </div>
          <div v-else class="session-history-list">
            <div v-for="session in chatSessions" :key="session.id" class="history-item" @click="viewSession(session)">
              <div class="history-main">
                <div class="history-title-row">
                  <h4>{{ session.title }}</h4>
                  <el-tag size="small" :type="getSessionTypeType(session.session_type)">{{ getSessionTypeLabel(session.session_type) }}</el-tag>
                  <el-tag size="small" :type="getStatusType(session.status)">{{ session.status }}</el-tag>
                </div>
                <p class="history-preview" v-if="session.last_message">{{ session.last_message }}</p>
                <div class="history-meta">
                  <span>{{ formatDateTime(session.updated_at) }}</span>
                  <span>{{ session.message_count || 0 }} 条消息</span>
                </div>
              </div>
              <div class="history-actions">
                <el-button size="small" type="primary" @click.stop="continueSession(session)">继续</el-button>
                <el-button size="small" @click.stop="exportSession(session)"><el-icon><Download /></el-icon></el-button>
                <el-button size="small" type="danger" @click.stop="deleteSession(session.id)"><el-icon><Delete /></el-icon></el-button>
              </div>
            </div>
          </div>
        </el-card>
      </el-tab-pane>

      <el-tab-pane label="诊断记录" name="diagnosis">
        <el-card>
          <div v-if="diagLoading" class="loading-state">
            <el-icon class="loading-icon"><Loading /></el-icon> 加载中...
          </div>
          <div v-else-if="diagnosisRecords.length === 0" class="empty-state">
            <el-icon class="empty-icon"><FirstAidKit /></el-icon>
            <p>暂无诊断记录</p>
          </div>
          <div v-else class="diagnosis-history-list">
            <div v-for="diag in diagnosisRecords" :key="diag.id" class="history-item" @click="viewDiagnosis(diag)">
              <div class="history-main">
                <div class="history-title-row">
                  <h4>{{ diag.crop }} - {{ diag.final_diagnosis || '诊断中' }}</h4>
                  <el-tag size="small" :type="getConfidenceType(diag.confidence)">
                    {{ diag.confidence ? (diag.confidence * 100).toFixed(0) + '%' : '未知' }}
                  </el-tag>
                  <el-tag size="small" :type="getStatusType(diag.status)">{{ getDiagnosisStatusLabel(diag.status) }}</el-tag>
                </div>
                <p class="history-preview">{{ diag.symptoms?.join('、') || '无症状描述' }}</p>
                <div class="history-meta">
                  <span>{{ formatDateTime(diag.created_at) }}</span>
                  <span v-if="diag.expert_reviewed"><el-icon><Check /></el-icon> 已专家审核</span>
                </div>
              </div>
              <div class="history-actions">
                <el-button size="small" @click.stop="viewDiagnosisDetail(diag)"><el-icon><View /></el-icon> 查看</el-button>
                <el-button size="small" @click.stop="exportDiagnosis(diag)"><el-icon><Download /></el-icon></el-button>
              </div>
            </div>
          </div>
        </el-card>
      </el-tab-pane>
    </el-tabs>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useChatStore } from '@/stores/chat'
import { sessionApi, chatApi } from '@/api'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useRouter } from 'vue-router'
import { Clock, ChatDotRound, FirstAidKit, Loading, Download, Delete, View, Check } from '@element-plus/icons-vue'
import AppTopbar from '@/components/AppTopbar.vue'

const router = useRouter()
const chatStore = useChatStore()

const activeTab = ref('chat')
const chatLoading = ref(false)
const diagLoading = ref(false)
const chatSessions = ref<any[]>([])
const diagnosisRecords = ref<any[]>([])

onMounted(async () => {
  await loadChatHistory()
  await loadDiagnosisHistory()
})

const handleTabChange = async (tab: any) => {
  if (tab.name === 'chat' && chatSessions.value.length === 0) {
    await loadChatHistory()
  } else if (tab.name === 'diagnosis' && diagnosisRecords.value.length === 0) {
    await loadDiagnosisHistory()
  }
}

const loadChatHistory = async () => {
  chatLoading.value = true
  try {
    const sessions = await sessionApi.list({ session_type: 'chat', limit: 100 }) as any[]
    // 获取每个会话的最后一条消息和消息数
    for (const session of sessions) {
      const messages = await sessionApi.getMessages(session.id)
      session.message_count = messages.length
      session.last_message = messages[messages.length - 1]?.content?.substring(0, 60) || '无消息'
    }
    chatSessions.value = sessions
  } catch (error) {
    console.error('加载对话历史失败:', error)
    ElMessage.error('加载失败')
  } finally {
    chatLoading.value = false
  }
}

const loadDiagnosisHistory = async () => {
  diagLoading.value = true
  try {
    diagnosisRecords.value = await chatApi.listDiagnoses({ limit: 100 }) as any[]
  } catch (error) {
    console.error('加载诊断历史失败:', error)
  } finally {
    diagLoading.value = false
  }
}

const viewSession = (session: any) => {
  chatStore.selectSession(session.id)
  router.push('/')
}

const continueSession = (session: any) => {
  chatStore.selectSession(session.id)
  router.push('/')
}

const exportSession = async (session: any) => {
  try {
    const result = await chatStore.exportSession(session.id, 'markdown')
    const blob = new Blob([result.content], { type: 'text/markdown;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = result.filename
    a.click()
    URL.revokeObjectURL(url)
    ElMessage.success('导出成功')
  } catch {
    ElMessage.error('导出失败')
  }
}

const deleteSession = async (id: string) => {
  try {
    await ElMessageBox.confirm('确定删除该会话吗？', '提示', { type: 'warning' })
    await sessionApi.delete(id)
    ElMessage.success('删除成功')
    loadChatHistory()
  } catch {}
}

const viewDiagnosis = (diag: any) => {
  // 跳转到诊断详情
  router.push(`/diagnosis?diagId=${diag.id}`)
}

const viewDiagnosisDetail = (diag: any) => {
  router.push(`/diagnosis?diagId=${diag.id}`)
}

const exportDiagnosis = (diag: any) => {
  const content = `诊断记录导出
作物: ${diag.crop}
症状: ${diag.symptoms?.join('、') || '无'}
诊断: ${diag.final_diagnosis || '未完成'}
可信度: ${diag.confidence ? (diag.confidence * 100).toFixed(0) + '%' : '未知'}
状态: ${getDiagnosisStatusLabel(diag.status)}
时间: ${formatDateTime(diag.created_at)}`
  const blob = new Blob([content], { type: 'text/plain;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `诊断记录_${diag.crop}_${Date.now()}.txt`
  a.click()
  URL.revokeObjectURL(url)
  ElMessage.success('导出成功')
}

const formatDateTime = (dateStr: string) => {
  return new Date(dateStr).toLocaleString('zh-CN')
}

const getSessionTypeType = (type: string) => {
  const types: Record<string, any> = { chat: 'primary', diagnosis: 'success', image: 'warning' }
  return types[type] || 'info'
}

const getSessionTypeLabel = (type: string) => {
  const labels: Record<string, string> = { chat: '聊天', diagnosis: '诊断', image: '图片' }
  return labels[type] || type
}

const getStatusType = (status: string) => {
  const types: Record<string, any> = { active: 'success', completed: 'info', archived: 'warning' }
  return types[status] || 'info'
}

const getConfidenceType = (confidence?: number) => {
  if (!confidence) return 'info'
  if (confidence >= 0.8) return 'success'
  if (confidence >= 0.5) return 'warning'
  return 'danger'
}

const getDiagnosisStatusLabel = (status: string) => {
  const labels: Record<string, string> = { pending: '待诊断', in_progress: '诊断中', completed: '已完成', reviewed: '已审核' }
  return labels[status] || status
}
</script>

<style scoped>
.history-page { min-height: 100vh; background: var(--ag-bg); }
.page-body { max-width: 1000px; margin: 0 auto; padding: 24px 20px; }
.page-header { margin-bottom: 22px; }
.page-header h1 { font-size: 22px; color: var(--ag-text); margin: 0 0 6px; display: flex; align-items: center; gap: 8px; }
.page-header p { color: var(--ag-text-2); margin: 0; font-size: 13.5px; }

.loading-state { display: flex; justify-content: center; align-items: center; padding: 40px; gap: 8px; color: var(--ag-text-3); }
.loading-icon { font-size: 24px; color: var(--ag-primary); animation: spin 1s linear infinite; }
@keyframes spin { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }

.empty-state { text-align: center; padding: 40px; color: var(--ag-text-3); }
.empty-icon { font-size: 48px; margin-bottom: 16px; color: #d9d9d9; }
.empty-state p { margin: 0 0 16px; }

.history-item { display: flex; justify-content: space-between; align-items: flex-start; padding: 16px; border: 1px solid var(--ag-border); border-radius: var(--ag-radius-sm); margin-bottom: 12px; cursor: pointer; transition: all 0.2s; gap: 16px; background: var(--ag-surface); }
.history-item:hover { border-color: var(--ag-primary); box-shadow: var(--ag-shadow-sm); }
.history-main { flex: 1; min-width: 0; }
.history-title-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
.history-title-row h4 { margin: 0; font-size: 15px; color: var(--ag-text); }
.history-preview { margin: 0 0 8px; font-size: 13px; color: var(--ag-text-2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.history-meta { display: flex; flex-wrap: wrap; gap: 16px; font-size: 11px; color: var(--ag-text-3); }
.history-actions { flex-shrink: 0; display: flex; flex-direction: column; gap: 4px; }
</style>
