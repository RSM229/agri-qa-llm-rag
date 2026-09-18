<template>
  <aside class="settings-panel">
    <div class="panel-header">
      <el-icon class="settings-icon"><Setting /></el-icon>
      <h4>设置</h4>
    </div>

    <el-form label-position="top" class="settings-form">
      <el-form-item label="文本对话服务商">
        <el-select v-model="form.textProvider" style="width: 100%" @change="onProviderChange">
          <el-option v-for="p in providers" :key="p.value" :label="p.label" :value="p.value" />
        </el-select>
      </el-form-item>

      <el-form-item label="默认模型">
        <el-select v-model="form.model" style="width: 100%">
          <el-option v-for="m in modelOptions[form.textProvider]" :key="m" :label="m" :value="m" />
        </el-select>
      </el-form-item>

      <el-form-item label="Temperature（创造性）">
        <el-slider v-model="form.temperature" :min="0" :max="2" :step="0.1" show-input />
      </el-form-item>

      <el-form-item label="最大输出长度">
        <el-input-number v-model="form.maxTokens" :min="256" :max="8192" :step="256" />
      </el-form-item>

      <el-form-item label="自动降级切换">
        <el-switch v-model="form.autoFallback" />
      </el-form-item>

      <el-form-item label="RAG 知识检索">
        <el-switch v-model="form.useRag" />
      </el-form-item>

      <el-button type="primary" :loading="saving" style="width: 100%" @click="handleSave">
        <el-icon><Download /></el-icon>
        保存设置
      </el-button>
    </el-form>

    <el-divider />

    <div class="section-title">账号</div>
    <div class="account-section">
      <el-button text @click="showPasswordDialog = true">
        <el-icon><Lock /></el-icon> 修改密码
      </el-button>
      <el-button text type="danger" @click="handleLogout">
        <el-icon><SwitchButton /></el-icon> 退出登录
      </el-button>
    </div>

    <el-dialog v-model="showPasswordDialog" title="修改密码" width="360px">
      <el-form :model="pwdForm" label-width="80px">
        <el-form-item label="原密码">
          <el-input v-model="pwdForm.oldPassword" type="password" show-password />
        </el-form-item>
        <el-form-item label="新密码">
          <el-input v-model="pwdForm.newPassword" type="password" show-password />
        </el-form-item>
        <el-form-item label="确认密码">
          <el-input v-model="pwdForm.confirmPassword" type="password" show-password />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showPasswordDialog = false">取消</el-button>
        <el-button type="primary" :loading="changingPwd" @click="handleChangePassword">确定</el-button>
      </template>
    </el-dialog>

    <el-divider />

    <div class="api-hint">
      <p><el-icon><Key /></el-icon> API Key 在后端 <code>.env</code> 中配置</p>
    </div>
  </aside>
</template>

<script setup lang="ts">
import { ref, reactive, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Setting, Download, Key, Lock, SwitchButton } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const authStore = useAuthStore()
const emit = defineEmits<{
  (e: 'update-settings', settings: any): void
}>()

const saving = ref(false)
const showPasswordDialog = ref(false)
const changingPwd = ref(false)

const form = reactive({
  textProvider: 'deepseek',
  model: 'deepseek-chat',
  temperature: 0.7,
  maxTokens: 2048,
  autoFallback: true,
  useRag: true,
})

const pwdForm = reactive({
  oldPassword: '',
  newPassword: '',
  confirmPassword: '',
})

const providers = [
  { value: 'deepseek', label: 'DeepSeek（推荐）' },
  { value: 'tongyi', label: '阿里通义' },
  { value: 'zhipu', label: '智谱GLM' },
  { value: 'openai', label: 'OpenAI（备用）' },
]

const modelOptions: Record<string, string[]> = {
  deepseek: ['deepseek-chat', 'deepseek-reasoner'],
  tongyi: ['qwen-turbo', 'qwen-max', 'qwen-vl-max'],
  zhipu: ['glm-4-flash', 'glm-4-air', 'glm-4v-flash'],
  openai: ['gpt-4o', 'gpt-4', 'gpt-3.5-turbo'],
}

const onProviderChange = () => {
  const models = modelOptions[form.textProvider]
  if (models && models.length > 0) {
    form.model = models[0]
  }
}

onMounted(async () => {
  // 从用户设置加载
  form.textProvider = authStore.settings.text_provider || 'deepseek'
  form.model = authStore.settings.model || 'deepseek-chat'
  form.temperature = authStore.settings.temperature ?? 0.7
  form.maxTokens = authStore.settings.max_tokens ?? 2048
  form.autoFallback = authStore.settings.auto_fallback ?? true
  form.useRag = authStore.settings.use_rag ?? true
})

const handleSave = async () => {
  saving.value = true
  try {
    await authStore.saveSettings({
      text_provider: form.textProvider,
      model: form.model,
      temperature: form.temperature,
      max_tokens: form.maxTokens,
      auto_fallback: form.autoFallback,
      use_rag: form.useRag,
    })
    ElMessage.success('设置已保存')
    emit('update-settings', { ...form })
  } catch {
    ElMessage.error('保存失败')
  } finally {
    saving.value = false
  }
}

const handleChangePassword = async () => {
  if (!pwdForm.oldPassword || !pwdForm.newPassword) {
    ElMessage.warning('请填写完整')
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
  changingPwd.value = true
  try {
    await authStore.changePassword(pwdForm.oldPassword, pwdForm.newPassword)
    ElMessage.success('密码修改成功，请重新登录')
    showPasswordDialog.value = false
    authStore.logout()
    router.push('/login')
  } catch {
    ElMessage.error('修改失败')
  } finally {
    changingPwd.value = false
  }
}

const handleLogout = () => {
  authStore.logout()
  router.push('/login')
}
</script>

<style scoped>
.panel-header {
  padding: 16px 20px;
  border-bottom: 1px solid #ebeef5;
  display: flex; align-items: center; gap: 8px;
}
.panel-header h4 { margin: 0; }
.settings-icon { font-size: 18px; color: var(--ag-primary); }

.settings-form { padding: 16px 20px; }

.section-title {
  padding: 0 20px 8px;
  font-size: 13px; font-weight: 600; color: #606266;
}

.account-section {
  padding: 0 20px;
  display: flex; flex-direction: column; gap: 4px;
}
.account-section .el-button { justify-content: flex-start; }

.api-hint {
  padding: 0 20px 20px;
  font-size: 12px; color: #909399;
}
.api-hint code { background: #f5f7fa; padding: 2px 6px; border-radius: 4px; }
</style>