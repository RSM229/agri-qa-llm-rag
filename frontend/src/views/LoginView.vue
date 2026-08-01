<template>
  <div class="login-page">
    <el-card class="login-card">
      <div class="login-header">
        <div class="logo-wrapper">
          <el-icon class="logo-icon"><Cherry /></el-icon>
        </div>
        <h1>CSM</h1>
        <p class="subtitle">基于大模型与RAG的农业病虫害智能问答系统</p>
      </div>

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

      <el-form :model="form" ref="formRef" label-width="80px" class="login-form">
        <el-form-item label="用户名" prop="username">
          <el-input v-model="form.username" placeholder="请输入用户名">
            <template #prefix>
              <el-icon><UserFilled /></el-icon>
            </template>
          </el-input>
        </el-form-item>
        <el-form-item label="密码" prop="password">
          <el-input v-model="form.password" type="password" placeholder="请输入密码" @keyup.enter="isLoginMode ? handleLogin() : handleRegister()">
            <template #prefix>
              <el-icon><Lock /></el-icon>
            </template>
          </el-input>
        </el-form-item>
        <el-form-item v-if="!isLoginMode" label="确认密码" prop="confirmPassword">
          <el-input v-model="form.confirmPassword" type="password" placeholder="请再次输入密码" @keyup.enter="handleRegister()">
            <template #prefix>
              <el-icon><Lock /></el-icon>
            </template>
          </el-input>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" class="submit-btn" @click="isLoginMode ? handleLogin() : handleRegister()">
            <el-icon v-if="isLoginMode"><User /></el-icon>
            <el-icon v-else><CircleCheck /></el-icon>
            {{ isLoginMode ? '登录' : '注册' }}
          </el-button>
        </el-form-item>
      </el-form>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { ElMessage } from 'element-plus'
import { Cherry, User, UserFilled, Lock, CircleCheck } from '@element-plus/icons-vue'

const router = useRouter()
const authStore = useAuthStore()
const formRef = ref()
const isLoginMode = ref(true)

const form = reactive({
  username: '',
  password: '',
  confirmPassword: '',
})

const handleLogin = async () => {
  if (!form.username || !form.password) {
    ElMessage.warning('请输入用户名和密码')
    return
  }
  const success = await authStore.login(form.username, form.password)
  if (success) {
    ElMessage.success('登录成功')
    router.push('/')
  } else {
    ElMessage.error('用户名或密码错误')
  }
}

const handleRegister = async () => {
  if (!form.username || !form.password || !form.confirmPassword) {
    ElMessage.warning('请填写完整信息')
    return
  }
  if (form.password.length < 6) {
    ElMessage.warning('密码长度至少6位')
    return
  }
  if (form.password !== form.confirmPassword) {
    ElMessage.error('两次输入的密码不一致')
    return
  }
  const success = await authStore.register(form.username, form.password)
  if (success) {
    ElMessage.success('注册成功，请登录')
    isLoginMode.value = true
    form.password = ''
    form.confirmPassword = ''
  } else {
    ElMessage.error('用户名已存在')
  }
}
</script>

<style scoped>
.login-page {
  min-height: 100vh;
  display: flex;
  justify-content: center;
  align-items: center;
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
}

.login-card {
  width: 420px;
  padding: 30px;
  box-shadow: 0 10px 40px rgba(0, 0, 0, 0.2);
}

.login-header {
  text-align: center;
  margin-bottom: 20px;
}

.logo-wrapper {
  width: 60px;
  height: 60px;
  margin: 0 auto 15px;
  background: linear-gradient(135deg, #10b981 0%, #059669 100%);
  border-radius: 50%;
  display: flex;
  justify-content: center;
  align-items: center;
}

.logo-icon {
  font-size: 32px;
  color: white;
}

.login-header h1 {
  font-size: 28px;
  color: #10b981;
  margin: 0 0 8px;
}

.subtitle {
  font-size: 14px;
  color: #999;
  margin: 0;
}

.mode-tabs {
  display: flex;
  margin-bottom: 20px;
  background: #f5f7fa;
  border-radius: 8px;
  padding: 4px;
}

.mode-tab {
  flex: 1;
  padding: 10px;
  border: none;
  background: transparent;
  border-radius: 6px;
  font-size: 14px;
  cursor: pointer;
  transition: all 0.2s;
}

.mode-tab.active {
  background: #fff;
  color: #10b981;
  font-weight: bold;
  box-shadow: 0 2px 4px rgba(0, 0, 0, 0.1);
}

.login-form {
  margin-bottom: 20px;
}

.submit-btn {
  width: 100%;
}
</style>
