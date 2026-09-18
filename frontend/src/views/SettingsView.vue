<template>
  <div class="settings-page">
    <AppTopbar />
    <div class="page-body">
      <div class="page-header">
        <h1><el-icon><Setting /></el-icon> 个人设置</h1>
        <p>管理您的账号信息、对话偏好和系统设置</p>
      </div>

      <el-row :gutter="20">
      <!-- 左侧菜单 -->
      <el-col :span="24" :lg="4">
        <el-menu
          :default-active="activeMenu"
          class="settings-menu"
          :collapse="false"
          :unique-opened="true"
          @select="handleMenuSelect"
        >
          <el-menu-item index="profile">
            <el-icon><User /></el-icon>
            <template #title>个人资料</template>
          </el-menu-item>
          <el-menu-item index="chat">
            <el-icon><ChatDotRound /></el-icon>
            <template #title>对话设置</template>
          </el-menu-item>
          <el-menu-item index="notification">
            <el-icon><Bell /></el-icon>
            <template #title>通知设置</template>
          </el-menu-item>
          <el-menu-item index="security">
            <el-icon><Lock /></el-icon>
            <template #title>安全设置</template>
          </el-menu-item>
          <el-menu-item index="data">
            <el-icon><Folder /></el-icon>
            <template #title>数据管理</template>
          </el-menu-item>
        </el-menu>
      </el-col>

      <!-- 右侧内容 -->
      <el-col :span="24" :lg="20">
        <el-card class="settings-content-card">
          <!-- 个人资料 -->
          <div v-if="activeMenu === 'profile'" class="settings-section">
            <h3>个人资料</h3>
            <el-form :model="profileForm" label-width="100px" ref="profileFormRef">
              <el-form-item label="用户名">
                <el-input v-model="profileForm.username" disabled placeholder="用户名不可修改" />
              </el-form-item>
              <el-form-item label="邮箱">
                <el-input v-model="profileForm.email" placeholder="请输入邮箱" />
              </el-form-item>
              <el-form-item label="所在地区">
                <el-input v-model="profileForm.region" placeholder="请输入所在地区（省/市/县）" />
              </el-form-item>
              <el-form-item label="常用作物">
                <el-select v-model="profileForm.crops" multiple placeholder="选择常用作物" filterable style="width: 100%">
                  <el-option v-for="crop in commonCrops" :key="crop" :label="crop" :value="crop" />
                </el-select>
              </el-form-item>
              <el-form-item label="头像">
                <el-upload
                  class="avatar-uploader"
                  action="#"
                  :auto-upload="false"
                  :on-change="handleAvatarChange"
                  :show-file-list="false"
                  list-type="picture-card"
                >
                  <img v-if="profileForm.avatar" :src="profileForm.avatar" class="avatar-preview" />
                  <el-icon v-else class="avatar-icon"><User /></el-icon>
                </el-upload>
              </el-form-item>
              <el-form-item>
                <el-button type="primary" @click="saveProfile">保存资料</el-button>
              </el-form-item>
            </el-form>
          </div>

          <!-- 对话设置 -->
          <div v-if="activeMenu === 'chat'" class="settings-section">
            <h3>对话设置</h3>
            <el-form :model="chatSettings" label-width="140px" ref="chatFormRef">
              <el-form-item label="默认 AI 服务商">
                <el-select v-model="chatSettings.textProvider" style="width: 100%" @change="onProviderChange">
                  <el-option label="DeepSeek（推荐）" value="deepseek" />
                  <el-option label="阿里通义" value="tongyi" />
                  <el-option label="智谱GLM" value="zhipu" />
                  <el-option label="OpenAI（备用）" value="openai" />
                </el-select>
              </el-form-item>
              <el-form-item label="默认模型">
                <el-select v-model="chatSettings.model" style="width: 100%">
                  <el-option v-for="m in modelOptions[chatSettings.textProvider]" :key="m" :label="m" :value="m" />
                </el-select>
              </el-form-item>
              <el-form-item label="Temperature (创造性)">
                <el-slider v-model="chatSettings.temperature" :min="0" :max="2" :step="0.1" show-input :marks="{0: '0', 0.5: '0.5', 1: '1', 1.5: '1.5', 2: '2'}" />
              </el-form-item>
              <el-form-item label="最大输出长度">
                <el-input-number v-model="chatSettings.maxTokens" :min="256" :max="8192" :step="256" controls-position="right" />
              </el-form-item>
              <el-form-item label="自动降级切换">
                <el-switch v-model="chatSettings.autoFallback" active-text="开启" inactive-text="关闭" />
              </el-form-item>
              <el-form-item label="启用 RAG 知识检索">
                <el-switch v-model="chatSettings.useRag" active-text="开启" inactive-text="关闭" />
              </el-form-item>
              <el-form-item>
                <el-button type="primary" @click="saveChatSettings">保存设置</el-button>
              </el-form-item>
            </el-form>
          </div>

          <!-- 通知设置 -->
          <div v-if="activeMenu === 'notification'" class="settings-section">
            <h3>通知设置</h3>
            <el-form :model="notificationSettings" label-width="140px">
              <el-form-item label="新消息提醒">
                <el-switch v-model="notificationSettings.newMessage" active-text="开启" inactive-text="关闭" />
              </el-form-item>
              <el-form-item label="诊断完成通知">
                <el-switch v-model="notificationSettings.diagnosisComplete" active-text="开启" inactive-text="关闭" />
              </el-form-item>
              <el-form-item label="系统公告">
                <el-switch v-model="notificationSettings.systemAnnouncement" active-text="开启" inactive-text="关闭" />
              </el-form-item>
              <el-form-item label="邮件通知">
                <el-switch v-model="notificationSettings.email" active-text="开启" inactive-text="关闭" />
              </el-form-item>
              <el-form-item>
                <el-button type="primary" @click="saveNotificationSettings">保存设置</el-button>
              </el-form-item>
            </el-form>
          </div>

          <!-- 安全设置 -->
          <div v-if="activeMenu === 'security'" class="settings-section">
            <h3>安全设置</h3>
            <el-card class="security-card phone-card">
              <template #header>
                <div class="card-header">
                  <span>手机号验证</span>
                  <el-tag :type="authStore.user?.phone_verified ? 'success' : 'warning'">
                    {{ authStore.user?.phone_verified ? '已验证' : '未验证' }}
                  </el-tag>
                </div>
              </template>
              <p class="security-hint">验证手机号后即可使用问答、智能诊断等核心功能。</p>
              <el-form label-width="100px">
                <el-form-item label="手机号">
                  <el-input v-model="phoneForm.phone" placeholder="请输入11位手机号" :disabled="!!authStore.user?.phone_verified" />
                </el-form-item>
                <el-form-item label="验证码">
                  <div class="code-row">
                    <el-input v-model="phoneForm.code" placeholder="请输入验证码" />
                    <el-button :disabled="phoneCountdown > 0 || !phoneForm.phone" @click="sendPhoneCode">
                      {{ phoneCountdown > 0 ? `${phoneCountdown}秒后重发` : '获取验证码' }}
                    </el-button>
                  </div>
                </el-form-item>
                <el-form-item>
                  <el-button type="primary" :disabled="!!authStore.user?.phone_verified" @click="verifyPhoneCode">验证并绑定</el-button>
                  <span v-if="devCode" class="dev-code">开发模式验证码：{{ devCode }}</span>
                </el-form-item>
              </el-form>
            </el-card>

            <el-card class="security-card" style="margin-top: 20px;">
              <template #header>
                <div class="card-header">
                  <span>修改密码</span>
                  <el-tag type="info">建议定期修改密码，提高账号安全性</el-tag>
                </div>
              </template>
              <el-form :model="pwdForm" label-width="100px" ref="pwdFormRef">
                <el-form-item label="当前密码" prop="oldPassword">
                  <el-input v-model="pwdForm.oldPassword" type="password" show-password placeholder="请输入当前密码" />
                </el-form-item>
                <el-form-item label="新密码" prop="newPassword">
                  <el-input v-model="pwdForm.newPassword" type="password" show-password placeholder="请输入新密码（至少6位）" />
                </el-form-item>
                <el-form-item label="确认密码" prop="confirmPassword">
                  <el-input v-model="pwdForm.confirmPassword" type="password" show-password placeholder="请再次输入新密码" />
                </el-form-item>
                <el-form-item>
                  <el-button type="primary" @click="changePassword">修改密码</el-button>
                </el-form-item>
              </el-form>
            </el-card>

            <el-card class="security-card" style="margin-top: 20px;">
              <template #header>
                <div class="card-header">
                  <span>登录设备管理</span>
                </div>
              </template>
              <div class="device-list">
                <div class="device-item current">
                  <div class="device-info">
                    <el-icon><Monitor /></el-icon>
                    <div>
                      <p>当前设备</p>
                      <span>{{ currentDevice }}</span>
                    </div>
                  </div>
                  <el-tag type="success">当前在线</el-tag>
                </div>
                <p class="device-hint">修改密码后系统会要求重新登录，以保护当前账号。</p>
              </div>
            </el-card>
          </div>

          <!-- 数据管理 -->
          <div v-if="activeMenu === 'data'" class="settings-section">
            <h3>数据管理</h3>
            
            <el-card class="data-card">
              <template #header>
                <span>导出我的数据</span>
              </template>
              <p class="data-desc">导出您的所有对话记录、诊断历史、个人设置等数据</p>
              <el-button type="primary" @click="exportMyData">
                <el-icon><Download /></el-icon> 导出所有数据 (JSON)
              </el-button>
              <el-button @click="exportMyData('markdown')" style="margin-left: 12px;">
                <el-icon><Document /></el-icon> 导出对话记录
              </el-button>
            </el-card>

            <el-card class="data-card" style="margin-top: 20px;" v-if="authStore.isExpert">
              <template #header>
                <div class="card-header">
                  <span>知识库索引管理</span>
                  <el-tag type="warning">专家/管理员功能</el-tag>
                </div>
              </template>
              <p class="data-desc">重建向量索引，同步最新知识库数据到 RAG 检索系统</p>
              <el-button type="danger" :loading="rebuildingIndex" @click="rebuildIndex">
                <el-icon><Refresh /></el-icon> 重建向量索引
              </el-button>
            </el-card>

            <el-card class="data-card" style="margin-top: 20px;">
              <template #header>
                <span>清理数据</span>
                <el-tag type="danger">危险操作</el-tag>
              </template>
              <p class="data-desc">以下操作不可恢复，请谨慎操作</p>
              <el-button type="danger" @click="clearChatHistory">清空对话历史</el-button>
              <el-button type="danger" style="margin-left: 12px;" @click="clearDiagnosisHistory">清空诊断记录</el-button>
            </el-card>
          </div>
        </el-card>
      </el-col>
      </el-row>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, onMounted } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { authApi, sessionApi, knowledgeApi } from '@/api'
import { ElMessage, ElMessageBox } from 'element-plus'
import { User, Setting, ChatDotRound, Bell, Lock, Folder, Download, Document, Refresh, Monitor } from '@element-plus/icons-vue'
import AppTopbar from '@/components/AppTopbar.vue'

const authStore = useAuthStore()

const activeMenu = ref('profile')

const profileForm = reactive({
  username: '',
  email: '',
  region: '',
  crops: [] as string[],
  avatar: '',
})

const chatSettings = reactive({
  textProvider: 'deepseek',
  model: 'deepseek-chat',
  temperature: 0.7,
  maxTokens: 2048,
  autoFallback: true,
  useRag: true,
})

const notificationSettings = reactive({
  newMessage: true,
  diagnosisComplete: true,
  systemAnnouncement: true,
  email: false,
})

const pwdForm = reactive({
  oldPassword: '',
  newPassword: '',
  confirmPassword: '',
})

const rebuildingIndex = ref(false)
const currentDevice = ref('')

const commonCrops = [
  '水稻', '小麦', '玉米', '番茄', '黄瓜', '辣椒', '茄子', '西红柿',
  '柑橘', '苹果', '葡萄', '香蕉', '荔枝', '龙眼', '芒果',
  '花生', '大豆', '棉花', '油菜', '甘蔗', '马铃薯', '红薯',
]

const modelOptions: Record<string, string[]> = {
  deepseek: ['deepseek-chat', 'deepseek-reasoner'],
  tongyi: ['qwen-turbo', 'qwen-max', 'qwen-vl-max'],
  zhipu: ['glm-4-flash', 'glm-4-air', 'glm-4v-flash'],
  openai: ['gpt-4o', 'gpt-4', 'gpt-3.5-turbo'],
}

const profileFormRef = ref<any>(null)
const chatFormRef = ref<any>(null)
const pwdFormRef = ref<any>(null)
const phoneForm = reactive({ phone: '', code: '' })
const phoneCountdown = ref(0)
const devCode = ref('')
let phoneTimer: ReturnType<typeof setInterval> | undefined

const handleMenuSelect = (key: string) => {
  activeMenu.value = key
}

const onProviderChange = () => {
  const models = modelOptions[chatSettings.textProvider]
  if (models && models.length > 0) {
    chatSettings.model = models[0]
  }
}

onMounted(async () => {
  // 加载用户信息
  if (authStore.user) {
    profileForm.username = authStore.user.username
    profileForm.email = authStore.user.email || ''
    profileForm.region = authStore.user.region || ''
    profileForm.crops = authStore.user.crops || []
    profileForm.avatar = authStore.user.avatar || ''
    phoneForm.phone = authStore.user.phone || ''
  }

  // 加载对话设置
  chatSettings.textProvider = authStore.settings.text_provider || 'deepseek'
  chatSettings.model = authStore.settings.model || 'deepseek-chat'
  chatSettings.temperature = authStore.settings.temperature ?? 0.7
  chatSettings.maxTokens = authStore.settings.max_tokens ?? 2048
  chatSettings.autoFallback = authStore.settings.auto_fallback ?? true
  chatSettings.useRag = authStore.settings.use_rag ?? true
  const savedNotifications = localStorage.getItem('notification_settings')
  if (savedNotifications) Object.assign(notificationSettings, JSON.parse(savedNotifications))

  // 检测当前设备
  currentDevice.value = `${navigator.platform} - ${navigator.userAgent.substring(0, 50)}...`
})

const saveProfile = async () => {
  try {
    await authStore.updateProfile({
      avatar: profileForm.avatar || undefined,
      region: profileForm.region,
      crops: profileForm.crops,
    })
    ElMessage.success('资料已保存')
  } catch {
    ElMessage.error('保存失败')
  }
}

const sendPhoneCode = async () => {
  try {
    const result = await authApi.sendPhoneCode(phoneForm.phone)
    devCode.value = result.dev_code || ''
    phoneCountdown.value = 60
    phoneTimer = setInterval(() => {
      phoneCountdown.value -= 1
      if (phoneCountdown.value <= 0 && phoneTimer) clearInterval(phoneTimer)
    }, 1000)
    ElMessage.success('验证码已发送')
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail || '验证码发送失败')
  }
}

const verifyPhoneCode = async () => {
  if (!phoneForm.phone || !phoneForm.code) {
    ElMessage.warning('请输入手机号和验证码')
    return
  }
  try {
    const result = await authApi.verifyPhoneCode(phoneForm.phone, phoneForm.code)
    authStore.token = result.access_token
    localStorage.setItem('token', result.access_token)
    authStore.user = result.user
    devCode.value = ''
    ElMessage.success('手机号验证成功')
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail || '验证码验证失败')
  }
}

const saveChatSettings = async () => {
  try {
    await authStore.saveSettings({
      text_provider: chatSettings.textProvider,
      model: chatSettings.model,
      temperature: chatSettings.temperature,
      max_tokens: chatSettings.maxTokens,
      auto_fallback: chatSettings.autoFallback,
      use_rag: chatSettings.useRag,
    })
    ElMessage.success('设置已保存')
  } catch {
    ElMessage.error('保存失败')
  }
}

const saveNotificationSettings = async () => {
  localStorage.setItem('notification_settings', JSON.stringify(notificationSettings))
  ElMessage.success('通知设置已保存')
}

const changePassword = async () => {
  try {
    await pwdFormRef.value?.validate()
  } catch {
    return
  }

  if (pwdForm.newPassword !== pwdForm.confirmPassword) {
    ElMessage.error('两次密码不一致')
    return
  }
  if (pwdForm.newPassword.length < 6) {
    ElMessage.warning('新密码至少6位')
    return
  }

  try {
    await authStore.changePassword(pwdForm.oldPassword, pwdForm.newPassword)
    ElMessage.success('密码修改成功，请重新登录')
    setTimeout(() => {
      authStore.logout()
      window.location.href = '/login'
    }, 1500)
  } catch {
    ElMessage.error('修改失败')
  }
}

const handleAvatarChange = (file: any) => {
  // 这里可以上传头像到服务器
  const reader = new FileReader()
  reader.onload = (e) => {
    profileForm.avatar = e.target?.result as string
  }
  reader.readAsDataURL(file.raw)
  ElMessage.success('头像已更新，请点击保存资料')
}

const exportMyData = async (format: 'json' | 'markdown' = 'json') => {
  try {
    ElMessage.info('正在准备数据...')
    const sessions = await sessionApi.list({ limit: 1000 })
    let allContent = ''

    if (format === 'json') {
      const data = {
        user: authStore.user,
        settings: authStore.settings,
        sessions: [] as any[],
        exportTime: new Date().toISOString(),
      }

      for (const session of sessions) {
        const messages = await sessionApi.getMessages(session.id)
        data.sessions.push({ ...session, messages })
      }

      allContent = JSON.stringify(data, null, 2)
    } else {
      allContent = '我的对话记录\n\n'
      for (const session of sessions) {
        const messages = await sessionApi.getMessages(session.id)
        allContent += `## ${session.title}\n\n`
        for (const msg of messages) {
          const role = msg.role === 'user' ? '用户' : 'AI助手'
          allContent += `### ${role} (${new Date(msg.created_at).toLocaleString('zh-CN')})\n\n${msg.content}\n\n`
        }
      }
    }

    const blob = new Blob([allContent], { type: format === 'json' ? 'application/json' : 'text/markdown' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `我的数据_${new Date().toISOString().split('T')[0]}.${format === 'json' ? 'json' : 'md'}`
    a.click()
    URL.revokeObjectURL(url)
    ElMessage.success('导出成功')
  } catch {
    ElMessage.error('导出失败')
  }
}

const rebuildIndex = async () => {
  try {
    await ElMessageBox.confirm('重建向量索引可能需要几分钟时间，期间检索功能可能不可用。确定继续？', '确认', {
      type: 'warning',
    })
    rebuildingIndex.value = true
    await knowledgeApi.rebuildIndex()
    ElMessage.success('索引重建完成')
  } catch (error) {
    console.error('重建索引失败:', error)
    ElMessage.error('重建失败')
  } finally {
    rebuildingIndex.value = false
  }
}

const clearChatHistory = async () => {
  try {
    await ElMessageBox.confirm('确定清空所有对话历史吗？此操作不可恢复！', '危险操作', {
      type: 'warning',
      confirmButtonText: '确定清空',
      confirmButtonClass: 'el-button--danger',
    })
    await sessionApi.clear('chat')
    ElMessage.success('聊天记录已清空')
  } catch {}
}

const clearDiagnosisHistory = async () => {
  try {
    await ElMessageBox.confirm('确定清空所有诊断记录吗？此操作不可恢复！', '危险操作', {
      type: 'warning',
      confirmButtonText: '确定清空',
      confirmButtonClass: 'el-button--danger',
    })
    await sessionApi.clear('diagnosis')
    ElMessage.success('诊断记录已清空')
  } catch {}
}
</script>

<style scoped>
.settings-page { min-height: 100vh; background: var(--ag-bg); }
.page-body { max-width: 1200px; margin: 0 auto; padding: 24px 20px; }
.page-header { margin-bottom: 22px; }
.page-header h1 { font-size: 22px; color: var(--ag-text); margin: 0 0 6px; display: flex; align-items: center; gap: 8px; }
.page-header p { color: var(--ag-text-2); margin: 0; font-size: 13.5px; }

.settings-menu { border-right: none; box-shadow: 2px 0 8px rgba(0,0,0,0.05); }
.settings-menu :deep(.el-menu-item) { padding: 12px 16px; }
.settings-menu :deep(.el-menu-item.is-active) { background: var(--ag-primary-soft); color: var(--ag-primary); border-right: 3px solid var(--ag-primary); }

.settings-content-card { height: 100%; min-height: 600px; }

.settings-section { padding: 8px 0; }
.code-row { display: flex; gap: 10px; width: 100%; }
.code-row .el-input { flex: 1; }
.security-hint { color: #7a8491; margin: -6px 0 18px 100px; }
.dev-code { margin-left: 12px; color: var(--ag-primary); font-size: 13px; }
.settings-section h3 { margin: 0 0 20px; font-size: 18px; color: #1a1a1a; padding-bottom: 12px; border-bottom: 1px solid #e8e8e8; }

.card-header { display: flex; justify-content: space-between; align-items: center; }

.avatar-uploader { width: 100px; height: 100px; }
.avatar-preview { width: 100%; height: 100%; border-radius: 50%; object-fit: cover; }
.avatar-icon { font-size: 40px; color: #999; display: flex; align-items: center; justify-content: center; width: 100%; height: 100%; }

.security-card :deep(.el-card__body) { padding: 20px; }
.device-list { margin-top: 12px; }
.device-item { display: flex; justify-content: space-between; align-items: center; padding: 12px; background: #f5f7fa; border-radius: 8px; }
.device-info { display: flex; align-items: center; gap: 12px; }
.device-info .el-icon { font-size: 24px; color: var(--ag-primary); }
.device-info p { margin: 0; font-weight: 500; }
.device-info span { font-size: 12px; color: #999; }
.device-hint { margin: 12px 0 0; font-size: 13px; color: #999; text-align: center; }

.data-card :deep(.el-card__body) { padding: 20px; }
.data-desc { margin: 0 0 16px; font-size: 13px; color: #666; }

@media (max-width: 768px) {
  .settings-page { padding: 12px; }
  .page-header h1 { font-size: 20px; }
}
</style>
