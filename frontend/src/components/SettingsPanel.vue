<template>
  <aside class="settings-panel">
    <div class="panel-header">
      <el-icon class="settings-icon"><Setting /></el-icon>
      <h4>设置</h4>
    </div>

    <el-form label-position="top" class="settings-form">
      <el-alert type="info" :closable="false" show-icon
        title="文本生成本地离线推理（Ollama · qwen2.5:latest）"
        description="系统默认全本地运行，不调用任何云端大模型 API。" />

      <el-form-item label="Temperature（创造性）">
        <el-slider v-model="form.temperature" :min="0" :max="2" :step="0.1" show-input />
      </el-form-item>

      <el-form-item label="最大输出长度">
        <el-input-number v-model="form.maxTokens" :min="256" :max="8192" :step="256" />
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

  </aside>
</template>

<script setup lang="ts">
import { ref, reactive, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Setting, Download, Lock, SwitchButton } from '@element-plus/icons-vue'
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
  textProvider: 'local',
  model: 'qwen2.5:latest',
  temperature: 0.7,
  maxTokens: 700,
  autoFallback: false,
  useRag: true,
})

const pwdForm = reactive({
  oldPassword: '',
  newPassword: '',
  confirmPassword: '',
})

onMounted(async () => {
  // 从用户设置加载：服务商/模型固定为本地 Ollama，不读取历史云端取值
  form.textProvider = 'local'
  form.model = 'qwen2.5:latest'
  form.temperature = authStore.settings.temperature ?? 0.7
  form.maxTokens = authStore.settings.max_tokens ?? 700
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

</style>