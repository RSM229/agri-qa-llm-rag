<template>
  <div class="diagnosis-page">
    <AppTopbar />
    <div class="page-body">
      <div class="page-header">
        <h1><el-icon><FirstAidKit /></el-icon> 智能病虫害诊断</h1>
        <p>上传图片或描述症状，补充少量关键信息即可获得辅助诊断建议</p>
      </div>

      <el-row :gutter="20" class="diagnosis-content">
      <!-- 左侧：诊断表单 -->
      <el-col :span="24" :md="14" :lg="15">
        <el-card class="diagnosis-card">
          <template #header>
            <div class="card-header">
              <span>新建诊断</span>
              <el-tag v-if="chatStore.currentDiagnosis?.status === 'completed'" type="success">已完成</el-tag>
              <el-tag v-else-if="chatStore.currentDiagnosis?.status === 'need_more_info'" type="warning">问诊中</el-tag>
              <el-tag v-else type="info">进行中</el-tag>
            </div>
          </template>

          <el-form :model="form" label-width="100px" class="diagnosis-form">
            <el-form-item label="作物" prop="crop">
              <el-select v-model="form.crop" placeholder="请选择或输入作物" filterable clearable style="width: 100%">
                <el-option v-for="crop in commonCrops" :key="crop" :label="crop" :value="crop" />
              </el-select>
            </el-form-item>

            <el-form-item label="症状描述" prop="symptoms">
              <el-input
                type="textarea"
                v-model="form.symptoms"
                :rows="4"
                placeholder="请详细描述症状，例如：叶片出现黄色斑点，边缘枯焦，逐渐扩大..."
                @keyup.enter="handleStartDiagnosis"
              />
            </el-form-item>

            <el-collapse v-model="optionalInfoOpen" class="optional-info">
              <el-collapse-item title="补充信息（可选）" name="optional">
                <el-form-item label="环境条件" prop="conditions">
                  <el-input
                    type="textarea"
                    v-model="form.conditions"
                    :rows="2"
                    placeholder="例如：近期连续降雨、田间湿度较高"
                  />
                </el-form-item>

                <el-form-item label="历史用药" prop="medications">
                  <el-input
                    type="textarea"
                    v-model="form.medications"
                    :rows="2"
                    placeholder="例如：已使用过的农药或肥料"
                  />
                </el-form-item>
              </el-collapse-item>
            </el-collapse>

            <el-form-item label="上传图片">
              <el-upload
                class="image-uploader"
                action="#"
                :auto-upload="false"
                :on-change="handleImageChange"
                :on-remove="handleImageRemove"
                :file-list="imageFileList"
                :limit="5"
                :on-exceed="handleExceed"
                list-type="picture-card"
              >
                <el-icon><Plus /></el-icon>
              </el-upload>
              <p class="upload-hint">可上传叶片、果实或整株照片；也可以只填写症状描述</p>
            </el-form-item>

            <el-form-item>
              <el-button type="primary" size="large" :loading="diagnosing" @click="handleStartDiagnosis" style="width: 100%">
              <el-icon v-if="!chatStore.currentDiagnosis || chatStore.currentDiagnosis.status === 'completed'"><FirstAidKit /></el-icon>
                <el-icon v-else><Refresh /></el-icon>
                {{ !chatStore.currentDiagnosis || chatStore.currentDiagnosis.status === 'completed' ? '开始诊断' : '继续问诊' }}
              </el-button>
            </el-form-item>
          </el-form>
          <p v-if="diagnosing" role="status">正在分析，请稍候。完成后结果会自动显示。</p>

          <!-- 问诊问题 -->
          <div v-if="chatStore.currentDiagnosis?.status === 'need_more_info' && chatStore.currentDiagnosis.questions?.length" class="questions-section">
            <h4>再补充几个关键信息，系统将直接生成诊断结果：</h4>
            <el-form :model="answers" class="answers-form">
              <el-form-item v-for="(_q, idx) in chatStore.currentDiagnosis.questions" :key="idx" :label="`问题 ${idx + 1}`">
                <el-input v-model="answers[`q${idx}`]" type="textarea" :rows="2" placeholder="请输入您的回答" />
              </el-form-item>
              <el-form-item>
                <el-button type="primary" :loading="diagnosing" @click="submitAnswers">提交回答</el-button>
                <el-button plain :disabled="diagnosing" @click="skipQuestions">跳过，直接生成结果</el-button>
              </el-form-item>
            </el-form>
          </div>
        </el-card>

        <!-- 诊断结果 -->
        <el-card v-if="chatStore.currentDiagnosis?.status === 'completed' && chatStore.currentDiagnosis.final_diagnosis" class="result-card">
          <template #header>
            <div class="card-header">
              <span>诊断结果</span>
              <el-tag :type="getConfidenceType(chatStore.currentDiagnosis.confidence)">
                可信度 {{ (chatStore.currentDiagnosis.confidence * 100).toFixed(0) }}%
              </el-tag>
            </div>
          </template>
          <div class="diagnosis-result" v-html="formatDiagnosisResult(chatStore.currentDiagnosis.final_diagnosis)"></div>
          
          <el-divider />
          
          <div class="result-actions">
            <el-button type="primary" @click="saveToSession">
              <el-icon><ChatDotRound /></el-icon> 保存到对话
            </el-button>
            <el-button @click="startNewDiagnosis">
              <el-icon><Refresh /></el-icon> 重新诊断
            </el-button>
            <el-button type="success" @click="exportDiagnosis">
              <el-icon><Download /></el-icon> 导出报告
            </el-button>
          </div>
        </el-card>
      </el-col>

      <!-- 右侧：候选病虫害 & 知识推荐 -->
      <el-col :span="24" :md="10" :lg="9">
        <el-card v-if="chatStore.currentDiagnosis?.candidates?.length" class="candidates-card">
          <template #header>
            <h4>候选病虫害</h4>
          </template>
          <div class="candidates-list">
            <el-collapse v-model="activeNames">
              <el-collapse-item v-for="(c, idx) in chatStore.currentDiagnosis.candidates" :key="idx" :name="String(idx)">
                <template #title>
                  <div class="candidate-title">
                    <span class="candidate-name">{{ c.name }}</span>
                    <el-tag :type="getConfidenceType(c.confidence)" size="small">
                      {{ (c.confidence * 100).toFixed(0) }}%
                    </el-tag>
                  </div>
                </template>
                <div class="candidate-content">
                  <p v-if="c.source"><strong>来源：</strong>{{ c.source }}</p>
                  <el-button size="small" type="text" @click="viewKnowledge(c.name)">
                    <el-icon><Reading /></el-icon> 查看相关知识
                  </el-button>
                </div>
              </el-collapse-item>
            </el-collapse>
          </div>
        </el-card>

        <el-card class="knowledge-recommend-card">
          <template #header>
            <h4>推荐知识</h4>
          </template>
          <div class="recommend-list" v-if="recommendedKnowledge.length">
            <div v-for="k in recommendedKnowledge" :key="k.id" class="recommend-item" @click="viewKnowledgeDetail(k)">
              <h5>{{ k.title }}</h5>
              <p>{{ k.content.substring(0, 80) }}...</p>
              <div class="recommend-meta">
                <el-tag size="small">{{ k.category }}</el-tag>
                <el-tag size="small" v-if="k.crop">{{ k.crop }}</el-tag>
              </div>
            </div>
          </div>
          <p v-else class="no-data">暂无推荐知识</p>
        </el-card>
      </el-col>
      </el-row>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, watch, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { useChatStore } from '@/stores/chat'
import { knowledgeApi, chatApi } from '@/api'
import { FirstAidKit, Refresh, Plus, Download, Reading, ChatDotRound } from '@element-plus/icons-vue'
import AppTopbar from '@/components/AppTopbar.vue'
import { compressImage } from '@/utils/imageCompress'
import { useRoute, useRouter } from 'vue-router'
import DOMPurify from 'dompurify'

const chatStore = useChatStore()
const route = useRoute()
const router = useRouter()

const form = reactive({
  crop: '',
  symptoms: '',
  conditions: '',
  medications: '',
})

const answers = reactive<Record<string, string>>({})
const imageFileList = ref<any[]>([])
const diagnosing = ref(false)
const activeNames = ref<string[]>(['0'])
const optionalInfoOpen = ref<string[]>([])
const recommendedKnowledge = ref<any[]>([])

const commonCrops = [
  '水稻', '小麦', '玉米', '番茄', '黄瓜', '辣椒', '茄子', '西红柿',
  '柑橘', '苹果', '葡萄', '香蕉', '荔枝', '龙眼', '芒果',
  '花生', '大豆', '棉花', '油菜', '甘蔗', '马铃薯', '红薯',
  '生姜', '大蒜', '洋葱', '白菜', '菠菜', '芹菜', '莴笋', '韭菜',
]

onMounted(async () => {
  const diagnosisId = route.query.diagId
  if (!diagnosisId || typeof diagnosisId !== 'string') return
  try {
    const diagnosis = await chatApi.getDiagnosis(diagnosisId)
    chatStore.currentDiagnosis = diagnosis as any
    form.crop = diagnosis.crop || ''
    form.symptoms = (diagnosis.symptoms || []).join('；')
    if (diagnosis.candidate_diseases?.length) {
      await loadRecommendedKnowledge(diagnosis.candidate_diseases[0].name)
    }
  } catch (error) {
    console.error('加载诊断记录失败:', error)
    ElMessage.error('诊断记录加载失败')
  }
})

const handleImageChange = async (file: any, fileList: any[]) => {
  imageFileList.value = fileList
  if (file.raw) {
    try {
      const compressed = await compressImage(file.raw, 1024, 1024, 0.8)
      // 替换为压缩后的文件
      file.url = compressed
    } catch (e) {
      console.error('图片压缩失败:', e)
    }
  }
}

const handleImageRemove = (_file: any, _fileList: any[]) => {
  imageFileList.value = _fileList
  // 文件已从列表移除
}

const handleExceed = () => {
  ElMessage.warning('最多只能上传 5 张图片')
}

const getImagesBase64 = (): string[] => {
  return imageFileList.value.map(f => f.url).filter(Boolean)
}

const handleStartDiagnosis = async () => {
  if (diagnosing.value) return
  if (!form.crop || (!form.symptoms.trim() && !getImagesBase64().length)) {
    ElMessage.warning('请选择作物，并填写症状或上传图片')
    return
  }

  diagnosing.value = true
  try {
    if (!chatStore.currentSessionId) {
      await chatStore.createSession('病虫害诊断', 'diagnosis')
    }
    const response = await chatStore.startDiagnosis({
      session_id: chatStore.currentSessionId!,
      crop: form.crop,
      symptoms: form.symptoms,
      conditions: form.conditions,
      medications: form.medications,
      images: getImagesBase64(),
    })
    
    // 加载推荐知识
    if (response.candidates?.length) {
      await loadRecommendedKnowledge(response.candidates[0].name)
    }
    
    ElMessage.success(response.message || '诊断完成')
  } catch (error) {
    console.error('诊断失败:', error)
    ElMessage.error('诊断失败，请重试')
  } finally {
    diagnosing.value = false
  }
}

const submitAnswers = async () => {
  if (diagnosing.value) return
  if (!chatStore.currentDiagnosis?.id) return

  const userResponse = Object.values(answers).join('；')
  if (!userResponse.trim()) {
    ElMessage.warning('请至少回答一个问题')
    return
  }

  diagnosing.value = true
  try {
    await chatStore.continueDiagnosis(chatStore.currentDiagnosis.id, userResponse)
    // 重置答案
    Object.keys(answers).forEach(k => answers[k] = '')
    ElMessage.success('回答已提交')
  } catch (error) {
    console.error('提交失败:', error)
    ElMessage.error('提交失败，请重试')
  } finally {
    diagnosing.value = false
  }
}

const skipQuestions = async () => {
  if (diagnosing.value) return
  if (!chatStore.currentDiagnosis?.id) return
  diagnosing.value = true
  try {
    await chatStore.continueDiagnosis(chatStore.currentDiagnosis.id, '', true)
    Object.keys(answers).forEach(k => answers[k] = '')
    ElMessage.success('已跳过补充问诊，诊断结果已生成')
  } catch (error) {
    console.error('跳过补充问诊失败:', error)
    ElMessage.error('生成诊断结果失败，请重试')
  } finally {
    diagnosing.value = false
  }
}

const loadRecommendedKnowledge = async (pestDisease: string) => {
  try {
    const response = await knowledgeApi.list({ pest_disease: pestDisease, status: 'published', limit: 5 })
    recommendedKnowledge.value = response
  } catch (error) {
    console.error('加载推荐知识失败:', error)
  }
}

const getConfidenceType = (confidence: number) => {
  if (confidence >= 0.8) return 'success'
  if (confidence >= 0.5) return 'warning'
  return 'danger'
}

const formatDiagnosisResult = (text: string) => {
  return DOMPurify.sanitize(text.replace(/#/g, '')
    .replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>')
    .replace(/\n/g, '<br>'))
}

const viewKnowledge = (name: string) => {
  router.push({ path: '/knowledge', query: { keyword: name } })
}

const viewKnowledgeDetail = (knowledge: any) => {
  // 查看知识详情
  router.push(`/knowledge/${knowledge.id}`)
}

const saveToSession = () => {
  if (chatStore.currentDiagnosis?.final_diagnosis) {
    chatStore.sendMessageStream(
      chatStore.currentSessionId!,
      `【诊断报告】\n${chatStore.currentDiagnosis.final_diagnosis}`
    )
    ElMessage.success('已保存到当前对话')
  }
}

const startNewDiagnosis = () => {
  chatStore.clearCurrentDiagnosis()
  form.crop = ''
  form.symptoms = ''
  form.conditions = ''
  form.medications = ''
  imageFileList.value = []
  Object.keys(answers).forEach(k => delete answers[k])
}

const exportDiagnosis = () => {
  if (!chatStore.currentDiagnosis) return
  const content = `农业病虫害诊断报告
===================
作物: ${form.crop}
症状: ${form.symptoms}
环境: ${form.conditions}
用药: ${form.medications}

诊断结果:
${chatStore.currentDiagnosis.final_diagnosis}

可信度: ${(chatStore.currentDiagnosis.confidence * 100).toFixed(0)}%
生成时间: ${new Date().toLocaleString('zh-CN')}
`
  const blob = new Blob([content], { type: 'text/plain;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `诊断报告_${form.crop}_${Date.now()}.txt`
  a.click()
  URL.revokeObjectURL(url)
  ElMessage.success('报告已导出')
}

// 监听诊断状态变化，自动加载推荐知识
watch(() => chatStore.currentDiagnosis?.candidates, (newVal) => {
  if (newVal?.length) {
    loadRecommendedKnowledge(newVal[0].name)
  }
}, { immediate: true })
</script>

<style scoped>
.diagnosis-page { min-height: 100vh; background: var(--ag-bg); }
.page-body { max-width: 1400px; margin: 0 auto; padding: 24px 20px; }
.page-header { margin-bottom: 22px; }
.page-header h1 { font-size: 22px; color: var(--ag-text); margin: 0 0 6px; display: flex; align-items: center; gap: 8px; }
.page-header p { color: var(--ag-text-2); margin: 0; font-size: 13.5px; }

.diagnosis-content { align-items: flex-start; }

.diagnosis-card, .result-card, .candidates-card, .knowledge-recommend-card { margin-bottom: 20px; }
.card-header { display: flex; justify-content: space-between; align-items: center; }

.diagnosis-form .el-form-item { margin-bottom: 16px; }
.upload-hint { margin: 8px 0 0; font-size: 12px; color: #999; }

.questions-section { margin-top: 20px; padding-top: 20px; border-top: 1px solid #e8e8e8; }
.questions-section h4 { margin: 0 0 16px; color: #1a1a1a; }
.answers-form .el-form-item { margin-bottom: 12px; }

.diagnosis-result { padding: 16px 0; line-height: 1.8; }
.result-actions { display: flex; gap: 12px; margin-top: 16px; justify-content: flex-end; }

.candidates-list { max-height: 400px; overflow-y: auto; }
.candidate-title { display: flex; justify-content: space-between; align-items: center; width: 100%; }
.candidate-name { font-weight: 500; }
.candidate-content { padding: 12px 0; }

.recommend-list { max-height: 300px; overflow-y: auto; }
.recommend-item { padding: 12px; border: 1px solid #e8e8e8; border-radius: 8px; margin-bottom: 8px; cursor: pointer; transition: all 0.2s; }
.recommend-item:hover { border-color: var(--ag-primary); background: var(--ag-primary-bg); }
.recommend-item h5 { margin: 0 0 6px; font-size: 14px; color: #1a1a1a; }
.recommend-item p { margin: 0 0 8px; font-size: 12px; color: #666; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.recommend-meta { display: flex; gap: 6px; }
.no-data { text-align: center; color: #999; padding: 20px; margin: 0; }

@media (max-width: 768px) {
  .diagnosis-page { padding: 12px; }
  .page-header h1 { font-size: 20px; }
}
</style>
