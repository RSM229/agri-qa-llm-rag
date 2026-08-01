<template>
  <div class="chat-input">
    <div v-if="isRecording" class="recording-indicator">
      <div class="recording-wave">
        <span v-for="i in 5" :key="i" class="wave-bar" :class="'bar-' + i"></span>
      </div>
      <span class="recording-text">
        正在聆听...
        <span v-if="interimText" class="interim">{{ interimText }}</span>
      </span>
      <el-button type="danger" size="small" text @click="stopRecording">停止</el-button>
    </div>

    <el-input
      v-model="inputText"
      type="textarea"
      :rows="2"
      :placeholder="isRecording ? '请使用语音输入...' : '输入您的问题或点击下方按钮使用语音/图片...'"
      class="input-area"
      :disabled="isRecording"
      @keyup.enter="handleSend"
    />

    <div v-if="previewImages.length > 0" class="image-preview">
      <div v-for="(img, index) in previewImages" :key="index" class="preview-item">
        <img :src="img" alt="预览" />
        <el-button type="text" size="small" @click="previewImages.splice(index, 1)">
          <el-icon><Close /></el-icon>
        </el-button>
        <div v-if="analyzingImage === index" class="analyzing-overlay">
          <el-icon class="spinning"><Loading /></el-icon>
          <span>识别中...</span>
        </div>
      </div>
    </div>

    <div class="input-actions">
      <el-tooltip content="上传图片识别病虫害" placement="top">
        <el-button type="text" class="action-btn" @click="triggerImageUpload">
          <el-icon><Picture /></el-icon>
        </el-button>
      </el-tooltip>

      <el-tooltip :content="isRecording ? '点击停止录音' : '点击开始语音输入'" placement="top">
        <el-button
          type="text"
          class="action-btn"
          :class="{ recording: isRecording }"
          @click="toggleRecording"
        >
          <el-icon><Microphone /></el-icon>
        </el-button>
      </el-tooltip>

      <el-tooltip content="清空输入" placement="top" v-if="inputText || previewImages.length">
        <el-button type="text" class="action-btn clear-btn" @click="clearInput">
          <el-icon><Delete /></el-icon>
        </el-button>
      </el-tooltip>

      <el-button type="primary" :disabled="!canSend || isRecording" @click="handleSend" size="default">
        <el-icon><ArrowRight /></el-icon>
        发送
      </el-button>
    </div>

    <input
      ref="imageInput"
      type="file"
      accept="image/*"
      multiple
      class="hidden-input"
      @change="handleImageSelect"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onUnmounted } from 'vue'
import { Picture, Microphone, ArrowRight, Close, Delete, Loading } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { useChatStore } from '@/stores/chat'
import { analyzeImage } from '@/api/chat'
import { compressImage } from '@/utils/imageCompress'

const props = defineProps<{
  sessionId: string
}>()

const chatStore = useChatStore()
const inputText = ref('')
const previewImages = ref<string[]>([])
const analyzingImage = ref<number>(-1)
const isRecording = ref(false)
const interimText = ref('')
const imageInput = ref<HTMLInputElement | null>(null)

// Web Speech API
const SpeechRecognition = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition
let recognition: any = null
let shouldRestart = false
let isManualStop = false

const canSend = computed(() => {
  return inputText.value.trim().length > 0 || previewImages.value.length > 0
})

const clearInput = () => {
  inputText.value = ''
  previewImages.value = []
}

const handleSend = async () => {
  if (!canSend.value || !props.sessionId) return

  const content = inputText.value.trim()

  if (previewImages.value.length > 0) {
    for (let i = 0; i < previewImages.value.length; i++) {
      const img = previewImages.value[i]
      const base64 = img.split(',')[1]
      analyzingImage.value = i
      try {
        const result = await analyzeImage(props.sessionId!, base64)
        console.log(`图片${i} 分析结果:`, result)
        if (result.success && result.content) {
          chatStore.sendMessageStreamFn(props.sessionId!, result.content)
        } else {
          const errMsg = result.error ? `（${result.error}）` : ''
          ElMessage.warning(`图片识别失败${errMsg}，已发送图片描述`)
          chatStore.sendMessageStreamFn(props.sessionId!, '我上传了一张图片，请帮我分析图片中的作物情况。')
        }
      } catch (e) {
        console.error(`图片${i}识别异常:`, e)
        ElMessage.error('图片识别请求异常，已发送图片描述')
        chatStore.sendMessageStreamFn(props.sessionId!, '我上传了一张图片，请帮我分析。')
      }
      analyzingImage.value = -1
    }
    previewImages.value = []
  }

  if (content) {
    chatStore.sendMessageStreamFn(props.sessionId!, content)
    inputText.value = ''
  }
}

const triggerImageUpload = () => {
  imageInput.value?.click()
}

const handleImageSelect = async (event: Event) => {
  const target = event.target as HTMLInputElement
  const files = target.files

  if (!files) return

  for (const file of Array.from(files)) {
    if (!file.type.startsWith('image/')) {
      ElMessage.warning('仅支持图片文件')
      continue
    }
    try {
      const compressed = await compressImage(file, 1024, 1024, 0.8)
      const base64Size = Math.round((compressed.length - compressed.indexOf(',') - 1) * 3 / 4)
      if (base64Size > 4 * 1024 * 1024) {
        ElMessage.warning('图片仍然过大，已进一步压缩')
        const smaller = await compressImage(file, 800, 800, 0.7)
        previewImages.value.push(smaller)
      } else {
        previewImages.value.push(compressed)
      }
    } catch (e) {
      console.error('图片压缩失败:', e)
      ElMessage.error('图片处理失败，请尝试其他图片')
    }
  }

  target.value = ''
}

const toggleRecording = () => {
  if (isRecording.value) {
    stopRecording()
  } else {
    startRecording()
  }
}

const startRecording = () => {
  if (isRecording.value) return

  if (!SpeechRecognition) {
    ElMessage.warning('当前浏览器不支持语音识别，请使用 Chrome 或 Edge 浏览器')
    return
  }

  isManualStop = false
  shouldRestart = true

  if (!recognition) {
    recognition = new SpeechRecognition()
    recognition.lang = 'zh-CN'
    recognition.continuous = true
    recognition.interimResults = true
    recognition.maxAlternatives = 1

    recognition.onstart = () => {
      isRecording.value = true
      interimText.value = ''
    }

    recognition.onresult = (event: any) => {
      let finalText = ''
      let interim = ''
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const result = event.results[i]
        if (result.isFinal) {
          finalText += result[0].transcript
        } else {
          interim += result[0].transcript
        }
      }
      if (finalText) {
        inputText.value = (inputText.value + finalText).trim()
      }
      interimText.value = interim
    }

    recognition.onerror = (event: any) => {
      console.warn('语音识别错误:', event.error)
      if (event.error === 'not-allowed' || event.error === 'service-not-allowed') {
        ElMessage.error('麦克风权限被拒绝，请在浏览器设置中允许访问麦克风')
        shouldRestart = false
        isRecording.value = false
        interimText.value = ''
      } else if (event.error === 'no-speech') {
        // No speech detected, will auto-restart via onend
      } else if (event.error === 'aborted') {
        // Normal stop, do not restart
      } else {
        ElMessage.error('语音识别出错，请重试')
        shouldRestart = false
        isRecording.value = false
        interimText.value = ''
      }
    }

    recognition.onend = () => {
      if (shouldRestart && !isManualStop) {
        try {
          recognition.start()
        } catch {
          isRecording.value = false
          interimText.value = ''
        }
      } else {
        isRecording.value = false
        interimText.value = ''
      }
    }
  }

  try {
    recognition.start()
  } catch (e) {
    console.error('启动语音识别失败:', e)
    ElMessage.error('启动语音识别失败，请重试')
    isRecording.value = false
  }
}

const stopRecording = () => {
  if (!isRecording.value) return

  isManualStop = true
  shouldRestart = false

  if (recognition) {
    try {
      recognition.stop()
    } catch {
      recognition.abort()
    }
  }

  isRecording.value = false
  interimText.value = ''
}

onUnmounted(() => {
  if (recognition && isRecording.value) {
    isManualStop = true
    shouldRestart = false
    try {
      recognition.abort()
    } catch {}
  }
})
</script>

<style scoped>
.chat-input {
  background: #fff;
  padding: 16px 24px;
  border-top: 1px solid #e8e8e8;
}

.recording-indicator {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 14px;
  background: #fef2f2;
  border: 1px solid #fecaca;
  border-radius: 8px;
  margin-bottom: 12px;
}

.recording-wave {
  display: flex;
  align-items: center;
  gap: 3px;
}

.wave-bar {
  width: 3px;
  height: 16px;
  background: #ef4444;
  border-radius: 2px;
  animation: wave 1s ease-in-out infinite;
}

.wave-bar.bar-1 { animation-delay: 0s; }
.wave-bar.bar-2 { animation-delay: 0.1s; }
.wave-bar.bar-3 { animation-delay: 0.2s; }
.wave-bar.bar-4 { animation-delay: 0.3s; }
.wave-bar.bar-5 { animation-delay: 0.4s; }

@keyframes wave {
  0%, 100% { transform: scaleY(0.3); }
  50% { transform: scaleY(1); }
}

.recording-text {
  flex: 1;
  color: #dc2626;
  font-size: 13px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.recording-text .interim {
  color: #991b1b;
  font-weight: 500;
  margin-left: 6px;
}

.input-area {
  margin-bottom: 12px;
}

.image-preview {
  display: flex;
  gap: 12px;
  margin-bottom: 12px;
  flex-wrap: wrap;
}

.preview-item {
  position: relative;
  width: 80px;
  height: 80px;
  border-radius: 8px;
  overflow: hidden;
  border: 1px solid #e8e8e8;
}

.preview-item img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.preview-item .el-button {
  position: absolute;
  top: 4px;
  right: 4px;
  padding: 0;
  width: 20px;
  height: 20px;
  background: rgba(0, 0, 0, 0.5);
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
}

.analyzing-overlay {
  position: absolute;
  inset: 0;
  background: rgba(0, 0, 0, 0.6);
  color: #fff;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  font-size: 11px;
}

.spinning {
  animation: spin 1s linear infinite;
}

@keyframes spin {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}

.input-actions {
  display: flex;
  justify-content: flex-end;
  align-items: center;
  gap: 10px;
}

.action-btn {
  color: #999;
  transition: all 0.3s;
}

.action-btn:hover {
  color: #10b981;
}

.action-btn.recording {
  color: #ef4444;
  animation: pulse 1s infinite;
}

@keyframes pulse {
  0%, 100% {
    transform: scale(1);
  }
  50% {
    transform: scale(1.15);
  }
}

.clear-btn:hover {
  color: #f59e0b !important;
}

.hidden-input {
  display: none;
}
</style>
