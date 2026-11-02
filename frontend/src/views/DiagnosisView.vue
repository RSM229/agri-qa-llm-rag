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
              <el-tag v-else-if="chatStore.currentDiagnosis?.status === 'failed'" type="danger">生成失败，请重新诊断</el-tag>
              <el-tag v-else-if="chatStore.currentDiagnosis?.status === 'inconclusive'" type="warning">信息不足，无法确定</el-tag>
              <el-tag v-else-if="chatStore.currentDiagnosis?.status === 'reviewed'" type="success">已复核</el-tag>
              <el-tag v-else-if="chatStore.currentDiagnosis?.status === 'need_more_info'" type="warning">问诊中</el-tag>
              <el-tag v-else type="info">进行中</el-tag>
            </div>
          </template>

          <el-form :model="form" label-width="100px" class="diagnosis-form">
            <el-form-item label="作物" prop="crop">
              <el-select
                v-model="form.crop"
                placeholder="请选择或输入作物"
                filterable
                allow-create
                default-first-option
                clearable
                style="width: 100%"
              >
                <el-option v-for="crop in commonCrops" :key="crop" :label="crop" :value="crop" />
              </el-select>
            </el-form-item>

            <el-form-item label="症状描述" prop="symptoms">
              <el-input
                type="textarea"
                v-model="form.symptoms"
                :rows="4"
                placeholder="例如：下部叶片先出现黄色小斑点，边缘枯焦，5 天内蔓延到整株，早晚潮湿时叶背有灰黑色霉层"
                @keyup.enter="handleStartDiagnosis"
              />
              <div class="field-tip">
                写清三点更准：<b>哪个部位</b>（叶/茎/果/根）· <b>什么表现</b>（发黄、斑点、卷曲、霉层、腐烂、萎蔫）· <b>多久了</b>、扩散快不快
              </div>
              <div class="symptom-hints">
                <span class="hints-caption">常见症状：</span>
                <el-check-tag
                  v-for="hint in SYMPTOM_PRESETS"
                  :key="hint"
                  :checked="isSymptomActive(hint)"
                  @change="toggleSymptom(hint)"
                >{{ hint }}</el-check-tag>
              </div>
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

            <!-- 诊断充分度提示：提交前让用户知道还差什么 -->
            <div class="sufficiency-panel" v-if="!chatStore.currentDiagnosis || isTerminalDiagnosis">
              <div class="sufficiency-head">
                <el-icon><InfoFilled /></el-icon>
                <span class="sufficiency-title">诊断充分度</span>
                <span class="sufficiency-badge" :class="sufficiencyLevel.class">{{ sufficiencyLevel.text }}</span>
              </div>
              <ul class="sufficiency-list">
                <li v-for="item in sufficiencyItems" :key="item.label" :class="{ done: item.done }">
                  <el-icon class="s-icon">
                    <Check v-if="item.done" />
                    <WarningFilled v-else-if="item.required" />
                    <InfoFilled v-else />
                  </el-icon>
                  <span class="s-label">{{ item.label }}</span>
                  <span v-if="!item.done && item.tip" class="s-tip">{{ item.tip }}</span>
                </li>
              </ul>
            </div>

            <el-form-item>
              <el-button type="primary" size="large" :loading="diagnosing" @click="handleStartDiagnosis" style="width: 100%">
              <el-icon v-if="!chatStore.currentDiagnosis || isTerminalDiagnosis"><FirstAidKit /></el-icon>
                <el-icon v-else><Refresh /></el-icon>
                {{ !chatStore.currentDiagnosis || isTerminalDiagnosis ? '开始诊断' : '继续问诊' }}
              </el-button>
            </el-form-item>
          </el-form>
          <p v-if="diagnosing" role="status">正在分析，请稍候。完成后结果会自动显示。</p>

          <!-- 问诊问题 -->
          <div v-if="chatStore.currentDiagnosis?.status === 'need_more_info' && chatStore.currentDiagnosis.questions?.length" class="questions-section">
            <h4>再补充几个关键信息，系统将直接生成诊断结果：</h4>
            <p class="questions-sub">答不上来就点下面的「常见情况」快速填入；只答一个问题也能生成结果。</p>
            <div class="answers-form">
              <div v-for="(q, idx) in chatStore.currentDiagnosis.questions" :key="idx" class="answer-item">
                <div class="answer-question">
                  <span class="answer-index">{{ idx + 1 }}</span>
                  <span class="answer-text">{{ q }}</span>
                </div>
                <el-input v-model="answers[`q${idx}`]" type="textarea" :rows="2" :placeholder="answerPlaceholder(q)" />
                <div class="answer-hints">
                  <span class="hints-caption">常见情况：</span>
                  <el-check-tag
                    v-for="hint in answerHints(q)"
                    :key="hint"
                    :checked="isHintActive(idx, hint)"
                    @change="toggleHint(idx, hint)"
                  >{{ hint }}</el-check-tag>
                </div>
              </div>
              <div class="answer-actions">
                <el-button type="primary" :loading="diagnosing" @click="submitAnswers">提交回答</el-button>
                <el-button plain :disabled="diagnosing" @click="skipQuestions">跳过，直接生成结果</el-button>
              </div>
            </div>
          </div>
        </el-card>

        <!-- 诊断结果 -->
        <el-card v-if="isTerminalDiagnosis && chatStore.currentDiagnosis?.final_diagnosis" class="result-card">
          <template #header>
            <div class="card-header">
              <span>诊断结果</span>
              <el-tag v-if="!['inconclusive', 'failed'].includes(chatStore.currentDiagnosis.status)" :type="getConfidenceType(chatStore.currentDiagnosis.confidence)">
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
import { ref, reactive, watch, onMounted, computed } from 'vue'
import { ElMessage } from 'element-plus'
import { useChatStore } from '@/stores/chat'
import { knowledgeApi, chatApi } from '@/api'
import { FirstAidKit, Refresh, Plus, Download, Reading, ChatDotRound, Check, WarningFilled, InfoFilled } from '@element-plus/icons-vue'
import AppTopbar from '@/components/AppTopbar.vue'
import { compressImage } from '@/utils/imageCompress'
import { useRoute, useRouter } from 'vue-router'
import DOMPurify from 'dompurify'

const chatStore = useChatStore()
const isTerminalDiagnosis = computed(() => ['completed', 'inconclusive', 'reviewed', 'failed'].includes(chatStore.currentDiagnosis?.status || ''))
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

// 作物选项：与知识库/图像模型的类目命名保持一致（统一用「番茄」，不收「西红柿」别名，
// 避免按作物统计时被拆成两类；别名靠 allow-create 手工输入即可）。
const commonCrops = [
  '水稻', '小麦', '玉米', '番茄', '黄瓜', '辣椒', '茄子',
  '柑橘', '苹果', '葡萄', '香蕉', '荔枝', '龙眼', '芒果',
  '花生', '大豆', '棉花', '油菜', '甘蔗', '马铃薯', '红薯',
  '生姜', '大蒜', '洋葱', '白菜', '菠菜', '芹菜', '莴笋', '韭菜',
]

// 追问的「常见情况」快捷选项：按问题关键词归类，点选后以「；」拼进答案框。
// 只做引导填空用，最终仍以用户在文本框里写的内容为准。
const ANSWER_HINT_RULES: Array<{ test: RegExp; hints: string[]; placeholder: string }> = [
  {
    test: /温|湿|天气|阴雨|气候|季节|通风|棚/,
    hints: ['连续阴雨', '高温高湿', '近期干旱', '昼夜温差大', '大棚密闭不通风'],
    placeholder: '如：连续一周阴雨，白天 28℃ 夜间 22℃，棚内湿度 85%',
  },
  {
    test: /部位|表现|症状|叶片|叶背|果实|茎|根|斑点|颜色|形态|霉|腐烂/,
    hints: ['叶片发黄', '叶片有斑点', '叶片卷曲皱缩', '叶背有霉层', '果实腐烂', '茎基部发黑', '整株萎蔫'],
    placeholder: '如：下部叶片先出现黄色小斑点，边缘枯焦，叶背有灰黑色霉层',
  },
  {
    test: /药|喷施|防治|施肥|处理/,
    hints: ['未用过药', '用过杀菌剂无效', '用过杀虫剂无效', '近期施过氮肥'],
    placeholder: '如：3 天前喷过一次多菌灵，没有效果',
  },
  {
    test: /品种|生育期|苗期|生长期|移栽|播|种植/,
    hints: ['苗期', '分蘖/拔节期', '开花期', '结果期', '采收期'],
    placeholder: '如：移栽后 20 天，处于分蘖期',
  },
  {
    test: /范围|蔓延|扩散|多少|几株|面积|发生/,
    hints: ['个别植株', '局部一片', '全田普遍', '近 3 天快速扩散', '一直缓慢发生'],
    placeholder: '如：先从田块东侧几株开始，3 天内扩散到约三分之一',
  },
  {
    test: /土壤|水分|灌溉|排水|地势/,
    hints: ['地势低洼积水', '沙壤土', '黏重土', '近期大水漫灌'],
    placeholder: '如：地势低洼，雨后积水 1~2 天',
  },
  {
    test: /虫|飞虫|蛀|虫粪|卵/,
    hints: ['见到小飞虫', '叶背有虫卵', '有蛀孔或虫粪', '未见虫体'],
    placeholder: '如：叶背有成片白色小飞虫，碰一下会飞起来',
  },
]

const answerHints = (question: string): string[] => {
  const rule = ANSWER_HINT_RULES.find((r) => r.test.test(question))
  return rule ? rule.hints.slice(0, 5) : ['不清楚', '无明显异常']
}

const answerPlaceholder = (question: string): string => {
  const rule = ANSWER_HINT_RULES.find((r) => r.test.test(question))
  return rule ? rule.placeholder : '可简写，多个情况用「；」隔开'
}

const splitAnswer = (value: string): string[] =>
  (value || '').split(/[；;，,]/).map((s) => s.trim()).filter(Boolean)

// 诊断充分度：实时告诉用户还差哪些信息，避免提交后才拿到「信息不足」。
// 「泛化症状」（发黄/斑点/卷曲等）即使填了多条也不足以区分病害，必须带具体细节才算达标——
// 稻瘟病、白叶枯病、胡麻叶斑病、纹枯病、缺素症在仅有泛化症状时高度共存。
const GENERIC_SYMPTOMS = new Set(['叶片发黄', '叶片有斑点', '叶片卷曲皱缩', '叶片枯焦'])
const sufficiencyItems = computed(() => {
  const hasCrop = !!form.crop.trim()
  const symptomList = splitAnswer(form.symptoms)
  const specific = symptomList.filter((s) => !GENERIC_SYMPTOMS.has(s)).length
  const hasImage = imageFileList.value.length > 0
  const hasConditions = !!form.conditions.trim()
  const hasMed = !!form.medications.trim()
  const symptomDone = symptomList.length >= 2 && specific > 0
  return [
    { label: '已选择作物', done: hasCrop, required: true, tip: '' },
    {
      label: '症状描述（≥2 条且含具体细节）',
      done: symptomDone,
      required: true,
      tip: '发黄/斑点/卷曲是多种病害共有表现，建议补充：病斑颜色与形状、发生部位、蔓延快慢',
    },
    {
      label: '上传叶片 / 果实照片',
      done: hasImage,
      required: false,
      tip: '有图可显著提升鉴别力，强烈建议上传',
    },
    { label: '环境条件（温湿度 / 天气）', done: hasConditions, required: false, tip: '' },
    { label: '既往用药', done: hasMed, required: false, tip: '' },
  ]
})

const sufficiencyLevel = computed(() => {
  const items = sufficiencyItems.value
  const requiredMissing = items.filter((i) => i.required && !i.done).length
  const recommendMissing = items.filter((i) => !i.required && !i.done).length
  if (requiredMissing > 0) return { text: '信息偏少，可能返回「信息不足」', class: 'level-bad' }
  if (recommendMissing > 0) return { text: '可出结果，补充图片 / 环境会更准', class: 'level-ok' }
  return { text: '信息较充分', class: 'level-good' }
})

// 症状描述里的一键短语，点一下追加、再点取消，避免用户只会写「叶子发黄」
const SYMPTOM_PRESETS = [
  '叶片发黄', '叶片有斑点', '叶片卷曲皱缩', '叶片枯焦',
  '叶背有灰白霉层', '水渍状斑', '整株萎蔫', '果实腐烂', '茎基部发黑',
]

const isSymptomActive = (hint: string): boolean => splitAnswer(form.symptoms).includes(hint)

const toggleSymptom = (hint: string) => {
  const parts = splitAnswer(form.symptoms)
  const at = parts.indexOf(hint)
  if (at >= 0) parts.splice(at, 1)
  else parts.push(hint)
  form.symptoms = parts.join('；')
}

const isHintActive = (idx: number, hint: string): boolean => splitAnswer(answers[`q${idx}`]).includes(hint)

const toggleHint = (idx: number, hint: string) => {
  const key = `q${idx}`
  const parts = splitAnswer(answers[key])
  const at = parts.indexOf(hint)
  if (at >= 0) parts.splice(at, 1)
  else parts.push(hint)
  answers[key] = parts.join('；')
}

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
    
    if (response.status === 'failed') ElMessage.error('诊断报告生成失败，请重试')
    else ElMessage.success(response.message || '诊断完成')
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

  // 按问题顺序拼成「问：… 答：…」，只带答过的问题；这样后端拿到的是成对信息，
  // 不会因为只答第 2 题而丢掉它对应的是哪个问题。
  // currentDiagnosis 是 any，显式标注后 map/filter 回调才有入参类型（否则 vue-tsc 报隐式 any）
  const questions: string[] = chatStore.currentDiagnosis.questions || []
  const pairs = questions
    .map((q, idx) => ({ q, a: (answers[`q${idx}`] || '').trim() }))
    .filter((item) => item.a)
    .map((item) => `问：${item.q} 答：${item.a}`)
  const userResponse = pairs.length
    ? pairs.join('；')
    : Object.values(answers).map((v) => (v || '').trim()).filter(Boolean).join('；')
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
    // 跳过不再直接判「信息不足」：后端会按现有信息做 best-effort 综合诊断，
    // 因此这里给的是「已生成、但可信度偏低、建议复核」的提示，而不是「已结束追问」。
    ElMessage.warning('已按现有信息生成综合诊断，可信度可能偏低，建议补充图片或咨询农技人员复核')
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

const saveToSession = async () => {
  const id = chatStore.currentDiagnosis?.id
  if (!id) return
  try {
    const saved = await chatApi.getDiagnosis(id)
    if (!saved.final_diagnosis) return ElMessage.warning('诊断尚未完成')
    await chatStore.selectSession(saved.session_id)
    router.push('/')
    ElMessage.success('报告已随诊断保存到对话')
  } catch { ElMessage.error('确认保存状态失败，请重试') }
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

const exportDiagnosis = async () => {
  if (!chatStore.currentDiagnosis) return
  try {
  const saved = await chatApi.getDiagnosis(chatStore.currentDiagnosis.id)
  const content = `农业病虫害诊断报告
===================
作物: ${saved.crop}
症状: ${(saved.symptoms || []).join("；")}
环境: ${saved.conditions || ""}
用药: ${saved.medications || ""}

诊断结果:
${saved.final_diagnosis}

防治建议:
${saved.treatment_advice || ""}

预防建议:
${saved.prevention_advice || ""}

可信度: ${((saved.confidence || 0) * 100).toFixed(0)}%
开始时间: ${new Date(saved.created_at).toLocaleString('zh-CN')}
结果更新时间: ${new Date(saved.updated_at || saved.created_at).toLocaleString('zh-CN')}
导出时间: ${new Date().toLocaleString('zh-CN')}
审核版本: ${saved.version}
`
  const blob = new Blob([content], { type: 'text/plain;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `诊断报告_${saved.crop}_${Date.now()}.txt`
  a.click()
  URL.revokeObjectURL(url)
  ElMessage.success('报告已导出')
  } catch { ElMessage.error('报告读取失败，请重试') }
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

/* 诊断充分度面板：提交前预判「会不会被判信息不足」 */
.sufficiency-panel {
  margin: 4px 0 18px; padding: 12px 14px;
  border: 1px solid var(--ag-border); border-radius: var(--ag-radius-sm);
  background: var(--ag-primary-bg);
}
.sufficiency-head { display: flex; align-items: center; gap: 6px; margin-bottom: 8px; }
.sufficiency-title { font-size: 13px; font-weight: 500; color: var(--ag-text); }
.sufficiency-badge {
  margin-left: auto; padding: 2px 8px; border-radius: 10px;
  font-size: 12px; line-height: 1.6; white-space: nowrap;
}
.sufficiency-badge.level-bad { background: #fdecec; color: #c0392b; }
.sufficiency-badge.level-ok { background: var(--ag-accent-soft); color: var(--ag-accent-dark); }
.sufficiency-badge.level-good { background: #e6f4ea; color: #23703f; }
.sufficiency-list { margin: 0; padding: 0; list-style: none; }
.sufficiency-list li {
  display: flex; flex-wrap: wrap; align-items: baseline; gap: 6px;
  padding: 3px 0; font-size: 12.5px; line-height: 1.6; color: var(--ag-text-2);
}
.sufficiency-list li .s-icon { flex: none; font-size: 13px; color: var(--ag-text-3); align-self: center; }
.sufficiency-list li.done .s-icon { color: #23703f; }
.sufficiency-list li.done .s-label { color: var(--ag-text-3); text-decoration: line-through; }
.sufficiency-list li .s-tip { flex-basis: 100%; padding-left: 19px; font-size: 11.5px; color: var(--ag-text-3); }

.questions-section { margin-top: 20px; padding-top: 20px; border-top: 1px solid #e8e8e8; }
.questions-section h4 { margin: 0 0 16px; color: #1a1a1a; }
.questions-sub { margin: -8px 0 16px; font-size: 13px; line-height: 1.6; color: #909399; }
.answer-item { margin-bottom: 18px; }
.answer-question { display: flex; gap: 8px; margin-bottom: 8px; font-size: 14px; line-height: 1.6; color: #1a1a1a; }
.answer-index {
  flex: none; width: 20px; height: 20px; margin-top: 2px; border-radius: 50%;
  display: inline-flex; align-items: center; justify-content: center;
  background: var(--el-color-primary); color: #fff; font-size: 12px;
}
.answer-text { font-weight: 500; }
.answer-hints { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-top: 8px; }
.hints-caption { font-size: 12px; color: #909399; }
.answer-hints .el-check-tag { font-size: 12px; font-weight: 400; }
.answer-actions { display: flex; gap: 12px; }
.field-tip { width: 100%; margin-top: 6px; font-size: 12px; line-height: 1.7; color: #909399; }
.field-tip b { font-weight: 500; color: #606266; }
.symptom-hints { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; width: 100%; margin-top: 8px; }
.symptom-hints .el-check-tag { font-size: 12px; font-weight: 400; }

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
