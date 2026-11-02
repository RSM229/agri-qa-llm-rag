<template>
  <div class="message-list" ref="listRef">
    <div v-for="message in messages" :key="message.id" class="message-item">
      <div class="message-bubble" :class="message.role">
        <div class="avatar">
          <el-avatar :size="36">
            <el-icon v-if="message.role === 'user'"><User /></el-icon>
            <el-icon v-else><ChatDotRound /></el-icon>
          </el-avatar>
        </div>
        <div class="content">
          <div class="role-label">{{ message.role === 'user' ? '用户' : 'AI助手' }}</div>
          <div v-if="message.images?.length" class="message-images">
            <el-image
              v-for="(image, index) in message.images"
              :key="`${message.id}-image-${index}`"
              :src="imageSrc(image)"
              :preview-src-list="message.images.map(imageSrc)"
              :initial-index="index"
              fit="contain"
              class="message-image"
              preview-teleported
              hide-on-click-modal
            >
              <template #error>
                <div class="image-error">
                  <el-icon><Picture /></el-icon>
                  <span>图片加载失败</span>
                </div>
              </template>
            </el-image>
          </div>
          <!-- 占位期间：气泡内显示三点，避免与下方输入指示器重复出现两个 AI 头像 -->
          <div v-if="isPending(message)" class="typing-indicator">
            <span class="dot"></span>
            <span class="dot"></span>
            <span class="dot"></span>
          </div>
          <div
            v-else-if="message.content"
            class="text"
            :class="{ streaming: isStreamingTail(message) }"
            v-html="formatContent(message.content)"
          ></div>

          <!-- 推理过程 -->
          <div v-if="message.reasoning_content" class="reasoning-section">
            <el-button
              type="text"
              size="small"
              class="reasoning-toggle"
              @click="toggleReasoning(message.id)"
            >
              <el-icon><component :is="expandedReasoning.includes(message.id) ? ArrowDown : ArrowRight" /></el-icon>
              {{ expandedReasoning.includes(message.id) ? '收起思考过程' : '查看思考过程' }}
            </el-button>
            <div v-show="expandedReasoning.includes(message.id)" class="reasoning-content">
              <div v-html="formatContent(message.reasoning_content)"></div>
            </div>
          </div>

          <!-- 知识来源 / 可追溯引用 -->
          <div v-if="hasSources(message)" class="sources-section">
            <el-button
              type="text"
              size="small"
              class="sources-toggle"
              @click="toggleSources(message.id)"
            >
              <el-icon><component :is="expandedSources.includes(message.id) ? ArrowDown : ArrowRight" /></el-icon>
              {{ expandedSources.includes(message.id) ? '收起参考来源' : '查看知识依据' }}
            </el-button>
            <div v-show="expandedSources.includes(message.id)" class="sources-content">
              <template v-if="message.metadata?.citations?.length">
                <el-tag
                  v-for="cite in message.metadata.citations"
                  :key="cite.index"
                  size="small"
                  effect="light"
                  class="source-tag clickable"
                  @click="openCitation(cite)"
                >
                  [{{ cite.index }}] {{ cite.title || cite.source }}
                </el-tag>
              </template>
              <template v-else>
                <el-tag
                  v-for="src in message.metadata?.retrieved_sources || []"
                  :key="src"
                  size="small"
                  effect="light"
                  class="source-tag"
                >{{ src }}</el-tag>
              </template>
            </div>
          </div>

          <!-- 图片质量提示 -->
          <div v-if="message.metadata?.quality && !message.metadata.quality.passed" class="quality-warning">
            <el-alert
              :title="'图片质量：' + message.metadata.quality.message"
              type="warning"
              show-icon
              :closable="false"
            />
          </div>

          <!-- 图片分析结果 -->
          <div v-if="message.metadata?.image_analysis" class="image-analysis">
            <el-alert
              :title="message.metadata.image_analysis.recognition_status ? '图片识别待确认' : '图片分析结果'"
              :description="formatImageAnalysis(message.metadata.image_analysis)"
              type="info"
              show-icon
              class="analysis-alert"
            />
          </div>

          <div v-if="!isPending(message) && !isStreamingTail(message)" class="message-footer">
            <span class="time">{{ formatTime(message.created_at) }}</span>
            <el-button
              type="text"
              size="small"
              class="copy-btn"
              @click="copyMessage(message.content)"
            >
              <el-icon><CopyDocument /></el-icon>
              复制
            </el-button>
            <el-button
              v-if="message.role === 'assistant'"
              type="text"
              size="small"
              class="speak-btn"
              :class="{ playing: speakingId === message.id }"
              @click="speakMessage(message)"
            >
              <el-icon><VideoPlay /></el-icon>
              {{ speakingId === message.id ? '停止' : '朗读' }}
            </el-button>
            <el-button
              v-if="message.role === 'assistant'"
              type="text"
              size="small"
              class="favorite-btn"
              @click="favoriteMessage(message)"
            >
              <el-icon><CollectionTag /></el-icon>
              收藏
            </el-button>
            <el-button
              v-if="message.role === 'assistant'"
              type="text"
              size="small"
              class="feedback-btn"
              @click="showFeedback(message.id)"
            >
              <el-icon><Star /></el-icon>
              评价
            </el-button>
          </div>
        </div>
      </div>
    </div>

    <!-- 说明：流式期间不再额外渲染输入指示器。sendMessageStream/sendVisionMessage
         都先插入 assistant 占位消息，占位态用三点、出字后用光标，避免出现两个 AI 头像 -->

    <!-- 知识依据详情 -->
    <el-dialog v-model="citationVisible" title="知识依据" width="620px" append-to-body>
      <div v-if="activeCitation" class="citation-detail">
        <h4>[{{ activeCitation.index }}] {{ activeCitation.title || activeCitation.source }}</h4>
        <div class="citation-meta">
          <el-tag v-if="activeCitation.crop" size="small" type="success">{{ activeCitation.crop }}</el-tag>
          <el-tag v-if="activeCitation.pest_disease" size="small">{{ activeCitation.pest_disease }}</el-tag>
          <span class="citation-source">来源：{{ activeCitation.source || '未知' }}</span>
          <span class="citation-score">相关度：{{ (activeCitation.score * 100).toFixed(1) }}%</span>
        </div>
        <p class="citation-text">{{ activeCitation.text }}</p>
      </div>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, watch, nextTick, onUnmounted } from 'vue'
import type { Message, Citation } from '@/types'
import { ElMessage } from 'element-plus'
import { User, ChatDotRound, ArrowRight, ArrowDown, VideoPlay, CopyDocument, Star, CollectionTag, Picture } from '@element-plus/icons-vue'
import { chatApi, favoriteApi } from '@/api'
import DOMPurify from 'dompurify'

const props = defineProps<{
  messages: Message[]
  isTyping: boolean
}>()

const emit = defineEmits<{
  (e: 'feedback', messageId: string): void
}>()

const citationVisible = ref(false)
const activeCitation = ref<Citation | null>(null)

const hasSources = (message: Message) => {
  return Boolean(
    message.metadata?.citations?.length ||
    message.metadata?.retrieved_sources?.length
  )
}

// 待答占位：助手消息已入列但既无正文也无思考内容，此时只显示三点，不显示空气泡与操作按钮
const isPending = (message: Message) => {
  return (
    message.role === 'assistant' &&
    props.isTyping &&
    !message.content &&
    !message.reasoning_content
  )
}

// 流式输出中的最后一条助手消息：用于在正文末尾显示闪烁光标
const isStreamingTail = (message: Message) => {
  if (!props.isTyping || message.role !== 'assistant' || !message.content) return false
  const last = props.messages[props.messages.length - 1]
  return Boolean(last && last.id === message.id)
}

const openCitation = (cite: Citation) => {
  activeCitation.value = cite
  citationVisible.value = true
}

const favoriteMessage = async (message: Message) => {
  try {
    await favoriteApi.create({
      item_type: 'message',
      item_id: message.id,
      title: message.content.slice(0, 50),
      content: message.content,
      metadata: message.metadata || {},
    })
    ElMessage.success('已加入收藏')
  } catch {
    ElMessage.error('收藏失败')
  }
}

const listRef = ref<HTMLElement | null>(null)
const expandedReasoning = ref<string[]>([])
const expandedSources = ref<string[]>([])
const speakingId = ref<string | null>(null)
const audioElement = ref<HTMLAudioElement | null>(null)
const isBrowserTTS = ref(false)
// 播放版本号：每次开始/停止朗读自增，迟到合成响应据此丢弃，避免停止后重播（B6-8）。
let speakReqSeq = 0

watch(
  () => [props.messages.length, props.isTyping],
  async () => {
    await nextTick()
    if (listRef.value) {
      listRef.value.scrollTop = listRef.value.scrollHeight
    }
  }
)

const formatTime = (dateStr: string) => {
  return new Date(dateStr).toLocaleTimeString('zh-CN', {
    hour: '2-digit',
    minute: '2-digit',
  })
}

// 服务端文件路径（/api/files/xxx.jpg）。注意：裸 base64 以 '/9j/4AAQ...' 开头，
// 也满足 startsWith('/')，必须按「扩展名」而不是按前缀判断，否则历史消息里的图片会被当路径请求而加载失败。
const SERVER_PATH_RE = /^\/[\w\-.%/]+\.(?:jpe?g|png|webp|gif)$/i
// 裸 base64 不带 MIME，必须按魔数判断：PNG 的 'iVBOR' 与 JPEG 的 '/9j/' 不同，
// 统一按 image/jpeg 声明会让 PNG/WebP/GIF 图片解码失败（表现就是历史记录里破图）。
const BASE64_SIGNATURES: Array<[string, string]> = [
  ['/9j/', 'image/jpeg'],
  ['iVBORw0KGgo', 'image/png'],
  ['R0lGOD', 'image/gif'],
  ['UklGR', 'image/webp'],
]
const imageSrc = (image: string) => {
  if (!image) return ''
  if (image.startsWith('data:') || image.startsWith('blob:')) return image
  if (SERVER_PATH_RE.test(image)) return image
  const mime = BASE64_SIGNATURES.find(([signature]) => image.startsWith(signature))?.[1] || 'image/jpeg'
  return `data:${mime};base64,${image}`
}

const formatContent = (content: string) => {
  return DOMPurify.sanitize(content.replace(/#/g, '')
    .replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>')
    .replace(/\*(.*?)\*/g, '<em>$1</em>')
    .replace(/\n\n/g, '</p><p>')
    .replace(/\n/g, '<br>')
    .replace(/^(.*)$/, '<p>$1</p>')
    .replace(/^<p><\/p>$/, ''))
}

const formatImageAnalysis = (analysis: any) => {
  if (analysis?.recognition_status) {
    return analysis.message || '暂无法可靠识别，请补充植物名称、症状和清晰近照。'
  }
  if (!analysis) return ''
  if (typeof analysis === 'string') return analysis
  if (analysis.result) return analysis.result

  if (analysis.provider === 'local_yolo_mobilenetv3') {
    const lines: string[] = []
    const type = analysis.diagnosis_type === 'local_region' ? '局部(定位区域)' : '全局'
    lines.push(`识别方式：${type}（${analysis.region_source === 'attention' ? '注意力定位' : analysis.region_source === 'yolo' ? 'YOLO检测' : '全图'}）`)
    if (analysis.crop || analysis.disease) {
      lines.push(`作物：${analysis.crop || '未知'}，病虫害：${analysis.disease || '未知'}`)
    }
    if (analysis.confidence != null) {
      lines.push(`置信度：${(Number(analysis.confidence) * 100).toFixed(1)}% (${analysis.confidence_level || ''})`)
    }
    const yolo = analysis.yolo || {}
    if (yolo.available) {
      lines.push(`YOLO 检测：${(yolo.count || 0) > 0 ? `检测到 ${yolo.count} 个疑似病害区域` : '未检测到明显病害区域'}`)
      if (yolo.count > 0 && Array.isArray(yolo.boxes)) {
        yolo.boxes.forEach((b: any, i: number) => {
          lines.push(`  区域${i + 1}: (${Math.round(b.x1)},${Math.round(b.y1)})-(${Math.round(b.x2)},${Math.round(b.y2)}) 置信度${b.confidence.toFixed(2)}`)
        })
      }
    }
    const attention = analysis.attention || {}
    if (attention.count > 0 && Array.isArray(attention.boxes)) {
      lines.push(`注意力定位：检出 ${attention.count} 个疑似病害区域`)
      attention.boxes.forEach((b: any, i: number) => {
        lines.push(`  区域${i + 1}: (${Math.round(b.x1)},${Math.round(b.y1)})-(${Math.round(b.x2)},${Math.round(b.y2)}) 置信度${b.confidence.toFixed(2)}`)
      })
    }
    if (Array.isArray(analysis.top_k) && analysis.top_k.length > 0) {
      lines.push('Top结果: ' + analysis.top_k.map((t: any) => `${t.disease}(${(t.confidence * 100).toFixed(1)}%)`).join(', '))
    }
    return lines.join('\n')
  }

  return JSON.stringify(analysis, null, 2)
}

const toggleReasoning = (messageId: string) => {
  const index = expandedReasoning.value.indexOf(messageId)
  if (index === -1) {
    expandedReasoning.value.push(messageId)
  } else {
    expandedReasoning.value.splice(index, 1)
  }
}

const toggleSources = (messageId: string) => {
  const index = expandedSources.value.indexOf(messageId)
  if (index === -1) {
    expandedSources.value.push(messageId)
  } else {
    expandedSources.value.splice(index, 1)
  }
}

const copyMessage = async (content: string) => {
  try {
    await navigator.clipboard.writeText(content)
    ElMessage.success('已复制到剪贴板')
  } catch {
    const ta = document.createElement('textarea')
    ta.value = content
    document.body.appendChild(ta)
    ta.select()
    document.execCommand('copy')
    document.body.removeChild(ta)
    ElMessage.success('已复制到剪贴板')
  }
}

const speakMessage = async (message: Message) => {
  if (speakingId.value === message.id) {
    // 停止：自增版本号，使在途合成响应失效，防止迟到响应重新播放（B6-8）。
    speakReqSeq++
    if (audioElement.value) {
      audioElement.value.pause()
      audioElement.value = null
    }
    if (isBrowserTTS.value) {
      speechSynthesis.cancel()
      isBrowserTTS.value = false
    }
    speakingId.value = null
    return
  }

  const reqId = ++speakReqSeq
  speakingId.value = message.id
  isBrowserTTS.value = false

  try {
    const result = await chatApi.synthesizeAudio(message.content)
    // 迟到响应：期间已停止或切换到其它消息，直接丢弃，不播放（B6-8）。
    if (reqId !== speakReqSeq || speakingId.value !== message.id) return
    if (result.success && result.url) {
      audioElement.value = new Audio(result.url)
      audioElement.value.onended = () => {
        speakingId.value = null
        audioElement.value = null
      }
      audioElement.value.onerror = () => {
        speakingId.value = null
        audioElement.value = null
      }
      audioElement.value.play()
    } else {
      const utterance = new SpeechSynthesisUtterance(message.content)
      utterance.lang = 'zh-CN'
      utterance.rate = 1
      utterance.onend = () => {
        speakingId.value = null
        isBrowserTTS.value = false
      }
      utterance.onerror = () => {
        speakingId.value = null
        isBrowserTTS.value = false
      }
      isBrowserTTS.value = true
      speechSynthesis.speak(utterance)
    }
  } catch (error) {
    if (reqId !== speakReqSeq) return
    console.error('语音播放失败:', error)
    speakingId.value = null
    isBrowserTTS.value = false
  }
}

const showFeedback = (messageId: string) => {
  emit('feedback', messageId)
}

// 卸载时统一停止播放并让在途合成失效，避免离开页面后仍出声或回调（B6-8）。
onUnmounted(() => {
  speakReqSeq++
  if (audioElement.value) {
    audioElement.value.pause()
    audioElement.value = null
  }
  if (isBrowserTTS.value) {
    speechSynthesis.cancel()
    isBrowserTTS.value = false
  }
  speakingId.value = null
})
</script>

<style scoped>
.message-list {
  flex: 1;
  overflow-y: auto;
  padding: 20px;
}
.message-list:empty { display: none; }

.message-item {
  margin-bottom: 20px;
}

.message-bubble {
  display: flex;
  gap: 12px;
}

.message-bubble.user {
  flex-direction: row-reverse;
}

.message-bubble.user .content {
  text-align: right;
}

.avatar {
  flex-shrink: 0;
}

.content {
  max-width: 75%;
}

.role-label {
  font-size: 12px;
  color: #999;
  margin-bottom: 4px;
}

.text {
  background: #fff;
  padding: 12px 16px;
  border-radius: 8px;
  font-size: 14px;
  line-height: 1.6;
  color: #333;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.08);
  white-space: pre-wrap;
  word-break: break-word;
}

.text p { margin: 0 0 8px; }
.text p:last-child { margin-bottom: 0; }
.text strong { color: var(--ag-primary); font-weight: 600; }
.text em { font-style: italic; }
.text ul, .text ol { padding-left: 20px; margin: 6px 0; }
.text li { margin-bottom: 4px; }
.text code { background: #f0f0f0; padding: 2px 6px; border-radius: 4px; font-size: 13px; }
.text blockquote { border-left: 3px solid var(--ag-primary); padding-left: 12px; margin: 8px 0; color: #666; font-style: italic; }

.message-bubble.assistant .text { background: var(--ag-primary-soft); border-radius: 8px; }
.message-bubble.user .text {
  background: var(--ag-primary);
  color: #fff;
  margin-left: auto;
  width: fit-content;
  max-width: 100%;
  text-align: left;
  /* 右下角收窄形成指向头像的“小尾巴” */
  border-radius: 14px 4px 14px 14px;
  box-shadow: 0 2px 10px rgba(17, 45, 32, 0.12);
}
.message-bubble.user .text strong { color: #fff; }

.message-footer {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 8px;
}

.time { font-size: 12px; color: #999; }

/* 用户上传图片：白底相框 + 圆角 + 轻阴影，点击可放大预览 */
.message-images {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 10px;
}
.message-bubble.user .message-images { justify-content: flex-end; }
.message-image {
  width: 220px;
  height: 220px;
  max-width: 100%;
  border-radius: 14px;
  overflow: hidden;
  background: #f7faf8;
  border: 1px solid rgba(0, 0, 0, 0.06);
  box-shadow: 0 4px 14px rgba(17, 45, 32, 0.1);
  cursor: zoom-in;
  transition: transform 0.18s ease, box-shadow 0.18s ease;
}
.message-image:hover {
  transform: translateY(-2px);
  box-shadow: 0 8px 22px rgba(17, 45, 32, 0.16);
}
.message-image :deep(img) { border-radius: 0; }
.image-error {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  height: 100%;
  font-size: 12px;
  color: var(--ag-text-3, #999);
}
.speak-btn, .copy-btn, .feedback-btn { font-size: 12px; padding: 0; }
.speak-btn { color: var(--ag-primary); }
.speak-btn:hover, .speak-btn.playing { color: var(--ag-primary-dark); }
.copy-btn { color: var(--ag-text-3); }
.copy-btn:hover { color: var(--ag-primary); }
.feedback-btn { color: var(--ag-accent); }
.feedback-btn:hover { color: var(--ag-accent-dark); }
.favorite-btn { color: var(--ag-primary); }
.favorite-btn:hover { color: var(--ag-primary-dark); }

.reasoning-section, .sources-section { margin-top: 8px; }
.reasoning-toggle, .sources-toggle { font-size: 12px; color: var(--ag-primary); padding: 0; }
.reasoning-toggle:hover, .sources-toggle:hover { color: var(--ag-primary-dark); }

.reasoning-content {
  background: #f5f5f5;
  padding: 12px 16px;
  border-radius: 8px;
  font-size: 13px;
  line-height: 1.6;
  color: #666;
  margin-top: 8px;
  border-left: 3px solid var(--ag-primary);
}

.sources-content {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
  padding: 8px;
  background: #f5f7fa;
  border-radius: 6px;
}

.source-tag { cursor: default; }
.source-tag.clickable { cursor: pointer; }
.source-tag.clickable:hover { background: var(--ag-primary); color: #fff; border-color: var(--ag-primary); }

.quality-warning { margin-top: 8px; }
.image-analysis { margin-top: 8px; }
.analysis-alert { margin: 0; }

.citation-detail h4 { margin: 0 0 10px; color: #1a1a1a; }
.citation-meta { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; }
.citation-source, .citation-score { font-size: 12px; color: #999; }
.citation-text { white-space: pre-wrap; line-height: 1.7; color: #333; background: #f7faf8; padding: 12px; border-radius: 8px; }

.typing-indicator {
  display: flex;
  gap: 4px;
  padding: 12px 16px;
  background: var(--ag-primary-soft);
  border-radius: 8px;
}

/* 流式正文末尾的闪烁光标，替代底部独立输入指示器 */
.text.streaming::after,
.text.streaming > :last-child::after {
  content: '';
  display: inline-block;
  width: 2px;
  height: 1em;
  margin-left: 3px;
  vertical-align: -2px;
  background: var(--ag-primary);
  animation: caret-blink 1s steps(1) infinite;
}

/* 有块级子元素时只保留最后一个子元素上的光标，避免另起一行出现两个 */
.text.streaming:has(> :last-child)::after {
  content: none;
  animation: none;
}

@keyframes caret-blink {
  0%, 50% { opacity: 1; }
  50.01%, 100% { opacity: 0; }
}

.dot {
  width: 6px;
  height: 6px;
  background: var(--ag-primary);
  border-radius: 50%;
  animation: bounce 1.4s infinite ease-in-out;
}
.dot:nth-child(1) { animation-delay: -0.32s; }
.dot:nth-child(2) { animation-delay: -0.16s; }

@keyframes bounce {
  0%, 80%, 100% { transform: scale(0); }
  40% { transform: scale(1); }
}

.empty-chat {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  height: 100%;
  color: #999;
}
.empty-icon { font-size: 64px; margin-bottom: 16px; color: #d9d9d9; }
.empty-chat h3 { font-size: 18px; margin: 0 0 8px; color: #666; }
.empty-chat p { margin: 0; }

@media (max-width: 600px) {
  .message-list { padding: 12px; }
  .message-bubble { gap: 8px; }
  .content { max-width: 85%; }
  .text { padding: 10px 14px; font-size: 13px; }
  .avatar :deep(.el-avatar) { width: 30px; height: 30px; }
  .empty-icon { font-size: 48px; }
}
</style>
