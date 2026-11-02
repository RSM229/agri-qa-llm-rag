<template>
  <div class="login-page">
    <div class="login-shell">
      <!-- 左侧品牌展示区 -->
      <aside class="brand-panel">
        <div class="brand-top">
          <div class="brand-logo-box">
            <AgriLogo :size="40" color="#fff" />
          </div>
          <div class="brand-name">
            <h1>AI赋农</h1>
            <p>农业病虫害智能问答与辅助诊断服务平台</p>
          </div>
        </div>

        <ul class="brand-features">
          <li>
            <AgriLogo :size="18" color="#c8941d" />
            <span>基于 RAG 的可信知识检索</span>
          </li>
          <li>
            <AgriLogo :size="18" color="#c8941d" />
            <span>文字 / 拍照 / 语音多模态交流</span>
          </li>
          <li>
            <AgriLogo :size="18" color="#c8941d" />
            <span>病虫害智能诊断与防治方案</span>
          </li>
          <li>
            <AgriLogo :size="18" color="#c8941d" />
            <span>专家审核与回答追溯</span>
          </li>
        </ul>

        <p class="brand-footer">服务农业 · 科技助农 · 丰收有道</p>
      </aside>

      <!-- 右侧表单卡片 -->
      <main class="login-main">
        <div class="mode-tabs">
          <button
            class="mode-tab"
            :class="{ active: isLoginMode }"
            @click="isLoginMode = true"
          >
            <el-icon><User /></el-icon>
            登录
          </button>
          <button
            class="mode-tab"
            :class="{ active: !isLoginMode }"
            @click="isLoginMode = false"
          >
            <el-icon><CircleCheck /></el-icon>
            注册
          </button>
        </div>

        <h2 class="form-title">{{ isLoginMode ? '欢迎回来' : '创建账号' }}</h2>
        <p class="form-subtitle">{{ isLoginMode ? '登录后体验智能农业问答' : '请使用管理员提供的一次性邀请码注册' }}</p>

        <el-form :model="form" ref="formRef" label-position="top" class="login-form">
          <el-form-item label="用户名" prop="username">
            <el-input v-model="form.username" placeholder="请输入用户名" size="large">
              <template #prefix>
                <el-icon><UserFilled /></el-icon>
              </template>
            </el-input>
          </el-form-item>
          <el-form-item label="密码" prop="password">
            <el-input v-model="form.password" type="password" placeholder="请输入密码" size="large" show-password @keyup.enter="isLoginMode ? handleLogin() : handleRegister()">
              <template #prefix>
                <el-icon><Lock /></el-icon>
              </template>
            </el-input>
          </el-form-item>
          <el-form-item v-if="!isLoginMode" label="确认密码" prop="confirmPassword">
            <el-input v-model="form.confirmPassword" type="password" placeholder="请再次输入密码" size="large" show-password @keyup.enter="handleRegister()">
              <template #prefix>
                <el-icon><Lock /></el-icon>
              </template>
            </el-input>
          </el-form-item>
          <el-form-item v-if="!isLoginMode" label="邮箱（用于账号联系）" prop="email">
            <el-input v-model="form.email" type="email" placeholder="选填" size="large" />
          </el-form-item>
          <el-form-item v-if="!isLoginMode" label="一次性邀请码" prop="invitation_code">
            <el-input v-model="form.invitation_code" placeholder="请联系管理员获取与用户名、邮箱对应的邀请码" size="large" />
          </el-form-item>
          <div class="account-links">
            <el-checkbox v-model="agreed">我已阅读并同意 <router-link to="/privacy" target="_blank">隐私政策</router-link></el-checkbox>
            <el-button v-if="isLoginMode" text type="primary" @click="forgotVisible = true">忘记密码？</el-button>
          </div>
          <el-form-item>
            <el-button type="primary" class="submit-btn" size="large" :loading="submitting" @click="isLoginMode ? handleLogin() : handleRegister()">
              {{ isLoginMode ? '登录' : '注册' }}
            </el-button>
          </el-form-item>
        </el-form>

        <p class="footer-links">基于大模型与 RAG 技术的智能农业问答平台</p>
        <el-dialog v-model="forgotVisible" title="找回密码" width="420px">
          <p>为保护账号安全，请联系系统管理员核验身份后重置密码。若账号填写过邮箱，请一并提供用户名和邮箱。</p>
          <el-alert title="管理员可在“后台管理 → 用户管理”中执行密码重置。" type="info" :closable="false" />
          <template #footer><el-button type="primary" @click="forgotVisible = false">我知道了</el-button></template>
        </el-dialog>
      </main>
    </div>
  </div>
</template>

<script setup lang="ts">
import { newPasswordError } from '@/utils/password'
import { ref, reactive } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { ElMessage } from 'element-plus'
import { User, UserFilled, Lock, CircleCheck } from '@element-plus/icons-vue'
import AgriLogo from '@/components/AgriLogo.vue'

const router = useRouter()
const authStore = useAuthStore()
const formRef = ref()
const isLoginMode = ref(true)
const submitting = ref(false)
const forgotVisible = ref(false)
const agreed = ref(false)

const form = reactive({
  username: '',
  password: '',
  confirmPassword: '',
  invitation_code: '',
  email: '',
})

const handleLogin = async () => {
  if (!agreed.value) {
    ElMessage.warning('请先阅读并同意隐私政策')
    return
  }
  if (!form.username || !form.password) {
    ElMessage.warning('请输入用户名和密码')
    return
  }
  submitting.value = true
  try {
    await authStore.login(form.username, form.password)
    ElMessage.success('登录成功')
    router.push('/')
  } catch {
    ElMessage.error('用户名或密码错误')
  } finally {
    submitting.value = false
  }
}

const handleRegister = async () => {
  if (!agreed.value) {
    ElMessage.warning('请先阅读并同意隐私政策')
    return
  }
  if (!form.username || !form.password || !form.confirmPassword) {
    ElMessage.warning('请填写完整信息')
    return
  }
  if (newPasswordError(form.password)) {
    ElMessage.warning(newPasswordError(form.password))
    return
  }
  if (form.password !== form.confirmPassword) {
    ElMessage.error('两次输入的密码不一致')
    return
  }
  submitting.value = true
  try {
    await authStore.register({ username: form.username, password: form.password, email: form.email || undefined, invitation_code: form.invitation_code })
    ElMessage.success('注册成功')
    router.push('/')
  } catch {
    ElMessage.error('注册失败，请稍后重试')
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.login-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  background: linear-gradient(150deg, var(--ag-bg) 0%, var(--ag-primary-bg) 100%);
}
.account-links { display:flex; align-items:center; justify-content:space-between; margin:-4px 0 14px; font-size:13px; }

.login-shell {
  display: flex;
  width: 100%;
  max-width: 960px;
  border-radius: var(--ag-radius);
  overflow: hidden;
  box-shadow: var(--ag-shadow-lg);
  background: var(--ag-surface);
}

/* ---- 左侧品牌区 ---- */
.brand-panel {
  width: 44%;
  min-width: 340px;
  padding: 44px 40px;
  background: linear-gradient(160deg, var(--ag-sidebar-from) 0%, var(--ag-sidebar-to) 100%);
  color: #fff;
  display: flex;
  flex-direction: column;
  justify-content: center;
  position: relative;
}
.brand-panel::before {
  content: '';
  position: absolute;
  inset: 0;
  background: radial-gradient(circle at 80% 20%, rgba(255,255,255,.08), transparent 45%),
              radial-gradient(circle at 15% 85%, rgba(255,255,255,.06), transparent 40%);
  pointer-events: none;
}

.brand-top { display: flex; align-items: center; gap: 14px; margin-bottom: 36px; }
.brand-logo-box {
  width: 64px; height: 64px; flex-shrink: 0;
  display: flex; align-items: center; justify-content: center;
  background: rgba(255,255,255,.14);
  border: 1px solid rgba(255,255,255,.22);
  border-radius: var(--ag-radius);
}
.brand-name h1 { font-size: 24px; font-weight: 700; letter-spacing: .5px; margin: 0; }
.brand-name p { font-size: 13px; opacity: .85; margin: 4px 0 0; }

.brand-features { list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: 14px; }
.brand-features li { display: flex; align-items: center; gap: 10px; font-size: 14px; opacity: .95; }
.brand-footer { margin-top: 40px; font-size: 12.5px; opacity: .75; letter-spacing: 1px; }

/* ---- 右侧表单区 ---- */
.login-main {
  flex: 1;
  min-width: 320px;
  padding: 44px 40px;
  background: var(--ag-surface);
}
.mode-tabs {
  display: flex;
  background: var(--ag-primary-bg);
  border-radius: var(--ag-radius);
  padding: 4px;
  margin-bottom: 24px;
}
.mode-tab {
  flex: 1;
  display: flex; align-items: center; justify-content: center; gap: 6px;
  padding: 11px; border: none; background: transparent;
  border-radius: var(--ag-radius-sm); font-size: 15px; cursor: pointer;
  color: var(--ag-text-2); transition: all .2s; font-weight: 500;
}
.mode-tab.active { background: var(--ag-surface); color: var(--ag-primary); box-shadow: var(--ag-shadow-sm); }
.form-title { font-size: 24px; font-weight: 700; color: var(--ag-text); margin: 0 0 4px; }
.form-subtitle { font-size: 14px; color: var(--ag-text-2); margin: 0 0 22px; }

.login-form :deep(.el-form-item__label) { font-weight: 600; color: var(--ag-text); padding-bottom: 6px; }
.submit-btn { width: 100%; font-size: 16px; letter-spacing: 4px; }
.footer-links { text-align: center; font-size: 12.5px; color: var(--ag-text-3); margin: 18px 0 0; }

/* ---- 响应式 ---- */
@media (max-width: 860px) {
  .brand-panel { display: none; }
  .login-shell { max-width: 460px; }
}
@media (max-width: 480px) {
  .login-main { padding: 30px 22px; }
  .form-title { font-size: 20px; }
}
</style>
