<template>
  <div class="chat-input">
    <!-- 语音录制指示器 -->
    <div v-if="isRecording" class="recording-indicator">
      <div class="recording-wave">
        <span v-for="i in 5" :key="i" class="wave-bar" :class="'bar-' + i"></span>
      </div>
      <span class="recording-text">
        {{ transcribing ? '正在识别录音...' : '正在录音...' }}
        <span v-if="interimText" class="interim">{{ interimText }}</span>
      </span>
      <el-button type="danger" size="small" text @click="stopRecording">停止</el-button>
    </div>

    <!-- 文字输入区域 -->
    <el-input
      v-model="inputText"
      type="textarea"
      :rows="1"
      :placeholder="isRecording ? '请使用语音输入...' : '输入您的问题，或点击下方按钮使用语音/图片...'"
      class="input-area"
      :disabled="isRecording"
      @keydown.enter.exact.prevent="handleSend"
    />

    <!-- 图片预览 -->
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

    <!-- 底部操作栏 -->
    <div class="input-actions">
      <div class="action-group">
        <!-- 语音输入 -->
        <el-dropdown trigger="click" @command="handleDialectCommand">
          <button
            class="action-btn-big voice-btn"
            :class="{ recording: isRecording }"
            @click="isRecording ? stopRecording() : startRecording()"
          >
            <el-icon class="action-icon"><Microphone /></el-icon>
            <span class="action-label">{{ isRecording ? '停止' : '语音' }}</span>
          </button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="zh-CN">普通话</el-dropdown-item>
              <el-dropdown-item command="yue">粤语</el-dropdown-item>
              <!-- 客家话：2026-10-28 起暂停对外露出（真实语料 0 条，识别质量不可用）。
                   后端仍支持 dialect=hakka，恢复只需取消下面这行注释。 -->
              <!-- <el-dropdown-item command="hakka">客家话</el-dropdown-item> -->
            </el-dropdown-menu>
          </template>
        </el-dropdown>

        <!-- 拍照/上传图片 -->
        <button class="action-btn-big" @click="triggerImageUpload">
          <el-icon class="action-icon"><Camera /></el-icon>
          <span class="action-label">拍照</span>
        </button>

        <!-- 诊断模式 -->
        <el-button
          type="text"
          class="action-btn-big"
          @click="toggleDiagnosisMode"
        >
          <el-icon class="action-icon"><FirstAidKit /></el-icon>
          <span class="action-label">诊断</span>
        </el-button>
      </div>

      <!-- 发送按钮 -->
      <el-button
        type="primary"
        size="large"
        :disabled="!canSend || isRecording"
        @click="handleSend"
        class="send-btn"
      >
        发送
      </el-button>
    </div>

    <!-- 隐藏的文件输入 -->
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
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useChatStore } from '@/stores/chat'
import { chatApi, healthApi } from '@/api'
import { compressImage } from '@/utils/imageCompress'
import { Close, Loading, Microphone, Camera, FirstAidKit } from '@element-plus/icons-vue'

const props = defineProps<{
  sessionId: string | null
  isDiagnosisMode?: boolean
}>()

const router = useRouter()
const chatStore = useChatStore()
const inputText = ref('')
const previewImages = ref<string[]>([])
const analyzingImage = ref<number>(-1)
const isRecording = ref(false)
const transcribing = ref(false)
const interimText = ref('')
const imageInput = ref<HTMLInputElement | null>(null)
const currentDialect = ref('zh-CN')
// 纯本地模式标记：默认按 true（保守），只有明确拿到 local_only=false 才允许浏览器实时识别。
const localOnly = ref(true)

onMounted(async () => {
  try {
    const health = await healthApi.check()
    localOnly.value = health?.local_only !== false
  } catch {
    localOnly.value = true
  }
})

const canSend = computed(() => {
  return inputText.value.trim().length > 0 || previewImages.value.length > 0
})

// Web Speech API
const SpeechRecognition = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition
let recognition: any = null
let mediaRecorder: MediaRecorder | null = null
let mediaStream: MediaStream | null = null
let audioChunks: Blob[] = []
let shouldRestart = false
let isManualStop = false
let cancelTranscribe = false
let recordAutoStopTimer: ReturnType<typeof setTimeout> | null = null

// 录音边界：最长时长与累计体积上限（B6-13）。前端限制仅为体验兜底，
// 真正的资源边界由后端 ASR 时长/大小上限负责。
const MAX_RECORD_MS = 60000
const MAX_RECORD_BYTES = 10 * 1024 * 1024

const handleDialectCommand = (command: string) => {
  currentDialect.value = command
  if (isRecording.value) {
    stopRecording()
    setTimeout(() => startRecording(), 200)
  }
}

const handleSend = async () => {
  if (!canSend.value || !props.sessionId) return

  const content = inputText.value.trim()

  // 如果有图片，先上传并分析
  if (previewImages.value.length > 0) {
    // 用户已输入文字时以输入内容为提示词，否则用默认提示；否则输入的文字会被静默丢弃
    const prompt = content || '请分析这张农作物图片'
    // 立刻清空输入框：视觉识别要等几十秒，期间留着已发出的文字容易让用户重复发送
    inputText.value = ''
    for (let i = 0; i < previewImages.value.length; i++) {
      const img = previewImages.value[i]
      const base64 = img.split(',')[1]
      analyzingImage.value = i
      try {
        await chatStore.sendVisionMessage(
          props.sessionId,
          new File([base64ToBlob(base64)], `image_${i}.jpg`, { type: 'image/jpeg' }),
          prompt,
        )
      } catch (e) {
        console.error(`图片${i}识别异常:`, e)
        ElMessage.error('图片识别请求异常')
      }
      analyzingImage.value = -1
    }
    previewImages.value = []
    return
  }

  // 发送文字内容
  if (content) {
    chatStore.sendMessageStream(props.sessionId!, content)
    inputText.value = ''
  }
}

const base64ToBlob = (base64: string) => {
  const byteCharacters = atob(base64)
  const byteNumbers = new Array(byteCharacters.length)
  for (let i = 0; i < byteCharacters.length; i++) {
    byteNumbers[i] = byteCharacters.charCodeAt(i)
  }
  const byteArray = new Uint8Array(byteNumbers)
  return new Blob([byteArray], { type: 'image/jpeg' })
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

const startRecording = async () => {
  if (isRecording.value) return

  // 普通话优先使用浏览器实时识别，避免服务端 ASR 网络或 API 配置异常导致不可用。
  // 粤语、客家话仍提交服务端模型识别。
  // 纯本地模式（LOCAL_ONLY）下禁用浏览器实时识别：其音频会发往浏览器厂商的远端服务，
  // 违反离线承诺；此时降级为上传服务端本地 ASR（B6-6）。
  const useBrowserRecognition = currentDialect.value === 'zh-CN' && !!SpeechRecognition && !localOnly.value
  if (!useBrowserRecognition && navigator.mediaDevices?.getUserMedia && window.MediaRecorder) {
    try {
      mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const mimeType = MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? 'audio/webm;codecs=opus' : 'audio/webm'
      mediaRecorder = new MediaRecorder(mediaStream, { mimeType })
      audioChunks = []
      let recordedBytes = 0
      mediaRecorder.ondataavailable = event => {
        if (event.data && event.data.size) {
          audioChunks.push(event.data)
          recordedBytes += event.data.size
          if (recordedBytes > MAX_RECORD_BYTES) {
            ElMessage.warning('录音体积过大，已自动停止')
            stopRecording()
          }
        }
      }
      mediaRecorder.onstop = transcribeRecording
      mediaRecorder.start(1000)  // 每秒取一片，便于统计累计体积
      isRecording.value = true
      interimText.value = currentDialect.value === 'yue' ? '粤语模式' : currentDialect.value === 'hakka' ? '客家话模式' : '普通话模式'
      // 到达最长时长自动停止（B6-13）
      recordAutoStopTimer = setTimeout(() => {
        ElMessage.warning('已达最长录音时长，已自动停止')
        stopRecording()
      }, MAX_RECORD_MS)
      return
    } catch (error) {
      console.warn('录音初始化失败，尝试浏览器语音识别:', error)
      mediaStream?.getTracks().forEach(track => track.stop())
      mediaStream = null
      if ((error as DOMException)?.name === 'NotAllowedError') {
        ElMessage.error('麦克风权限被拒绝，请在浏览器设置中允许访问麦克风')
        return
      }
    }
  }

  if (!SpeechRecognition) {
    ElMessage.warning('当前浏览器不支持语音识别，请使用 Chrome 或 Edge 浏览器')
    return
  }

  isManualStop = false
  shouldRestart = true

  if (!recognition) {
    recognition = new SpeechRecognition()
    recognition.lang = currentDialect.value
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
        // 无语音检测，将通过 onend 自动重启
      } else if (event.error === 'aborted') {
        // 正常停止，不重启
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
    recognition.lang = currentDialect.value
    recognition.start()
  } catch (e) {
    console.error('启动语音识别失败:', e)
    ElMessage.error('启动语音识别失败，请重试')
    isRecording.value = false
  }
}

const stopRecording = () => {
  if (!isRecording.value) return

  if (mediaRecorder && mediaRecorder.state !== 'inactive') {
    mediaRecorder.stop()
    isRecording.value = false
    interimText.value = ''
    if (recordAutoStopTimer) { clearTimeout(recordAutoStopTimer); recordAutoStopTimer = null }
    return
  }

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

const transcribeRecording = async () => {
  // 卸载/切账号等场景已置 cancelTranscribe：停止录音但不上传、不落库（B6-7）。
  if (cancelTranscribe) {
    cancelTranscribe = false
    mediaStream?.getTracks().forEach(track => track.stop())
    mediaStream = null
    mediaRecorder = null
    audioChunks = []
    isRecording.value = false
    interimText.value = ''
    return
  }
  const blob = new Blob(audioChunks, { type: mediaRecorder?.mimeType || 'audio/webm' })
  mediaStream?.getTracks().forEach(track => track.stop())
  mediaStream = null
  mediaRecorder = null
  audioChunks = []
  if (!blob.size) return
  transcribing.value = true
  try {
    const extension = blob.type.includes('ogg') ? 'ogg' : 'webm'
    const result = await chatApi.transcribeAudio(
      new File([blob], `recording.${extension}`, { type: blob.type }),
      undefined,
      undefined,
      currentDialect.value === 'zh-CN' ? '' : currentDialect.value,
    )
    if (result.success && result.text?.trim()) {
      inputText.value = `${inputText.value}${inputText.value ? ' ' : ''}${result.text}`.trim()
      ElMessage.success('语音识别完成，请确认文字后发送')
    } else {
      ElMessage.warning(result.text || '未识别到有效语音')
    }
  } catch (error) {
    console.error('服务端语音识别失败:', error)
    ElMessage.error('语音识别失败，请重试或使用文字输入')
  } finally {
    transcribing.value = false
  }
}

const toggleDiagnosisMode = () => {
  router.push('/diagnosis')
}

onUnmounted(() => {
  // 卸载即取消上传转写：置标志后停止录音，onstop 触发时不再上传（B6-7）。
  cancelTranscribe = true
  if (recordAutoStopTimer) { clearTimeout(recordAutoStopTimer); recordAutoStopTimer = null }
  if (recognition && isRecording.value) {
    isManualStop = true
    shouldRestart = false
    try {
      recognition.abort()
    } catch {}
  }
  if (mediaRecorder && mediaRecorder.state !== 'inactive') mediaRecorder.stop()
  mediaStream?.getTracks().forEach(track => track.stop())
})
</script>

<style scoped>
.chat-input {
  background: #fff;
  padding: 14px 20px;
  border-top: 1px solid #e8e8e8;
  flex-shrink: 0;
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

.input-area { margin-bottom: 12px; }
.input-area :deep(.el-textarea__inner) { min-height: 42px !important; }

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
.preview-item img { width: 100%; height: 100%; object-fit: cover; }
.preview-item .el-button {
  position: absolute; top: 4px; right: 4px; padding: 0;
  width: 20px; height: 20px;
  background: rgba(0, 0, 0, 0.5); border-radius: 50%;
  display: flex; align-items: center; justify-content: center;
}

.analyzing-overlay {
  position: absolute; inset: 0;
  background: rgba(0, 0, 0, 0.6); color: #fff;
  display: flex; flex-direction: column; align-items: center; justify-content: center;
  gap: 4px; font-size: 11px;
}
.spinning { animation: spin 1s linear infinite; }
@keyframes spin { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }

.input-actions {
  display: flex; justify-content: space-between; align-items: center; gap: 10px;
}
.action-group { display: flex; gap: 8px; }

.action-btn-big {
  display: flex; align-items: center; gap: 6px;
  padding: 8px 14px; border: 1px solid #e0e0e0; border-radius: 20px;
  background: #fff; cursor: pointer; transition: all 0.2s;
  font-size: 14px; color: #666;
}
.action-btn-big:hover { border-color: var(--ag-primary); color: var(--ag-primary); background: var(--ag-primary-bg); }
.action-btn-big.recording {
  border-color: #ef4444; color: #ef4444; background: #fef2f2;
  animation: pulse 1s infinite;
}
.action-icon { font-size: 18px; }
.action-label { font-size: 13px; font-weight: 500; }

.send-btn { height: 40px; padding: 0 24px; font-size: 15px; border-radius: 20px; }

@keyframes pulse {
  0%, 100% { transform: scale(1); }
  50% { transform: scale(1.15); }
}

.hidden-input { display: none; }

@media (max-width: 600px) {
  .chat-input { padding: 10px 12px; }
  .input-area { margin-bottom: 8px; }
  .action-btn-big { padding: 6px 10px; font-size: 13px; }
  .action-icon { font-size: 16px; }
  .send-btn { height: 36px; padding: 0 18px; font-size: 14px; }
}
</style>
