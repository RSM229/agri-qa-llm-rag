<template>
    <aside class="settings-panel">
        <div class="panel-header">
            <el-icon class="settings-icon"><Setting /></el-icon>
            <h4>设置</h4>
        </div>

        <el-form label-position="top" class="settings-form">
            <el-form-item label="文本对话服务商">
                <el-select v-model="defaultTextProvider" style="width: 100%">
                    <el-option label="DeepSeek（推荐）" value="deepseek" />
                    <el-option label="阿里通义" value="tongyi" />
                    <el-option label="OpenAI（备用对比）" value="openai" />
                </el-select>
                <el-tag size="small" type="success" style="margin-top: 4px">
                    <el-icon><Check /></el-icon>
                    API 已配置
                </el-tag>
            </el-form-item>

            <el-form-item label="默认模型">
                <el-select v-model="defaultModel" style="width: 100%">
                    <el-option v-for="m in modelOptions[defaultTextProvider]" :key="m" :label="m" :value="m" />
                </el-select>
            </el-form-item>

            <el-form-item label="Temperature">
                <el-slider v-model="temperature" :min="0" :max="2" :step="0.1" show-input />
            </el-form-item>

            <el-form-item label="Max Tokens">
                <el-input-number v-model="maxTokens" :min="256" :max="8192" :step="256" />
            </el-form-item>

            <el-form-item label="自动切换备用服务">
                <el-switch v-model="autoFallback" />
            </el-form-item>

            <el-button type="primary" :loading="saving" style="width: 100%" @click="handleSave">
                <el-icon><Download /></el-icon>
                保存设置
            </el-button>
        </el-form>

        <el-divider />

        <div class="api-hint">
            <p><el-icon><Key /></el-icon> API Key 在后端 <code>.env</code> 中配置：</p>
            <ul>
                <li>DEEPSEEK_API_KEY</li>
                <li>DASHSCOPE_API_KEY</li>
                <li>OPENAI_API_KEY</li>
            </ul>
        </div>
    </aside>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Setting, Check, Download, Key } from '@element-plus/icons-vue'

const emit = defineEmits<{
  (e: 'update-settings', settings: unknown): void
}>()

const saving = ref(false)
const defaultTextProvider = ref('deepseek')
const defaultModel = ref('deepseek-chat')
const temperature = ref(0.7)
const maxTokens = ref(2048)
const autoFallback = ref(true)

const modelOptions: Record<string, string[]> = {
  deepseek: ['deepseek-chat', 'deepseek-reasoner'],
  tongyi: ['qwen-turbo', 'qwen-max', 'qwen-vl-max'],
  openai: ['gpt-4o', 'gpt-4', 'gpt-3.5-turbo'],
}

const handleSave = () => {
  saving.value = true
  setTimeout(() => {
    saving.value = false
    ElMessage.success('设置已保存')
    emit('update-settings', {
      defaultTextProvider: defaultTextProvider.value,
      defaultModel: defaultModel.value,
      temperature: temperature.value,
      maxTokens: maxTokens.value,
      autoFallback: autoFallback.value,
    })
  }, 500)
}
</script>

<style scoped>
.panel-header {
    padding: 16px 20px;
    border-bottom: 1px solid #ebeef5;
    display: flex;
    align-items: center;
    gap: 8px;
}

.panel-header h4 {
    margin: 0;
}

.settings-icon {
    font-size: 18px;
    color: #10b981;
}

.settings-form {
    padding: 16px 20px;
}

.api-hint {
    padding: 0 20px 20px;
    font-size: 12px;
    color: #909399;
}

.api-hint code {
    background: #f5f7fa;
    padding: 2px 6px;
    border-radius: 4px;
}

.api-hint ul {
    padding-left: 20px;
}
</style>
