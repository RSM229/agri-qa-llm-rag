<template>
  <div class="learning-page">
    <AppTopbar />
    <main>
      <h1>持续改进中心</h1>
      <p>把核实过的纠错和图片积累为知识与训练材料。用户提交后先审核，模型更新后再评测。</p>
      <el-alert type="info" :closable="false" show-icon title="目前通过审核更新知识、准备训练数据，不会自动训练或替换模型。" />
      <div class="counts">
        <el-tag v-for="(count, status) in stats.counts" :key="status">{{ statusName(String(status)) }}：{{ count }}</el-tag>
      </div>
      <el-tabs v-model="tab">
        <el-tab-pane label="我的记忆" name="memory">
          <el-form label-position="top" class="form">
            <el-form-item label="在文字对话中使用我主动填写的背景资料"><el-switch v-model="memory.enabled" /></el-form-item>
            <el-form-item label="地区"><el-input v-model="memory.region" maxlength="80" placeholder="例如：浙江杭州；不需要填写详细住址" /></el-form-item>
            <el-form-item label="常种作物"><el-select v-model="memory.crops" multiple filterable allow-create default-first-option :multiple-limit="12" style="width:100%"><el-option v-for="crop in ['水稻','小麦','玉米','番茄','黄瓜','柑橘']" :key="crop" :value="crop" /></el-select></el-form-item>
            <el-form-item label="希望回答的详细程度"><el-radio-group v-model="memory.detail"><el-radio value="brief">简短</el-radio><el-radio value="normal">适中</el-radio><el-radio value="detailed">详细</el-radio></el-radio-group></el-form-item>
            <p>只用于你自己的文字对话，不会自动提取聊天记录或当作农业知识。当前问题明确提供的信息优先。</p>
            <el-button type="primary" :loading="busy" @click="saveMemory">保存记忆</el-button>
            <el-button :disabled="busy" @click="clearMemory">清除记忆</el-button>
          </el-form>
        </el-tab-pane>
        <el-tab-pane label="提交改进材料" name="submit">
          <el-form label-position="top" class="form">
            <el-form-item label="材料类型"><el-radio-group v-model="submission.kind"><el-radio value="text">文字纠错</el-radio><el-radio value="image">待标注图片</el-radio></el-radio-group></el-form-item>
            <el-form-item v-if="submission.kind === 'text'" label="关联我的反馈（可选）"><el-select v-model="submission.feedback_id" clearable style="width:100%"><el-option v-for="feedback in feedbacks" :key="feedback.id" :value="feedback.id" :label="`${feedback.rating}分 · ${feedback.comment || '未填写说明'}`" /></el-select></el-form-item>
            <el-form-item label="原问题或图片说明"><el-input v-model="submission.question" type="textarea" :rows="3" maxlength="4000" show-word-limit placeholder="请避免姓名、电话、住址等个人信息。说明哪里不准确或需要专家确认。" /></el-form-item>
            <el-form-item v-if="submission.kind === 'text'" label="你认为应怎样改正"><el-input v-model="submission.proposed_answer" type="textarea" :rows="4" maxlength="10000" placeholder="这是待核实的建议，不会直接当作正确答案学习。" /></el-form-item>
            <el-form-item v-else label="我拍摄且有权授权使用的图片">
              <input type="file" accept="image/jpeg,image/png,image/webp" @change="uploadImage" />
              <el-tag v-if="submission.file_id" type="success">图片已上传</el-tag>
            </el-form-item>
            <el-checkbox v-model="submission.consent">我有权提供这些材料，同意专家查看，并在去除个人信息后用于知识更新或训练数据导出。</el-checkbox>
            <p>可在“我的提交”撤回，阻止后续导出。已下载副本需由持有人删除或重新导出，不能远程收回。</p>
            <el-button type="primary" :loading="busy" :disabled="!submission.consent || !submission.question.trim() || (submission.kind === 'image' && !submission.file_id)" @click="submit">提交专家审核</el-button>
          </el-form>
        </el-tab-pane>
        <el-tab-pane label="我的提交" name="mine">
          <el-table :data="mine" empty-text="暂未提交学习材料">
            <el-table-column prop="question" label="问题或说明" min-width="220" show-overflow-tooltip />
            <el-table-column label="类型" width="90"><template #default="{ row }">{{ row.kind === 'image' ? '图片' : '文字' }}</template></el-table-column>
            <el-table-column label="状态" width="110"><template #default="{ row }">{{ statusName(row.status) }}</template></el-table-column>
            <el-table-column prop="review_note" label="审核说明" min-width="180" />
            <el-table-column label="操作" width="100"><template #default="{ row }"><el-button v-if="row.consent" text type="danger" :disabled="busy" @click="withdraw(row)">撤回授权</el-button></template></el-table-column>
          </el-table>
          <div class="pager"><el-button :disabled="mineOffset === 0 || busy" @click="loadMine(-50)">上一页</el-button><el-button :disabled="mine.length < 50 || busy" @click="loadMine(50)">下一页</el-button></div>
        </el-tab-pane>
        <el-tab-pane label="资料工具" name="tools">
          <el-card shadow="never">
            <h3>天气与农事环境 <el-tag :type="capabilities.weather ? 'success' : 'info'">{{ capabilities.weather ? '可按需联网查询' : '待管理员启用' }}</el-tag></h3>
            <p>只在点击时将所填坐标发送给天气服务；不会自动定位或读取个人记忆。</p>
            <el-input-number v-model="coordinates.latitude" :min="-90" :max="90" placeholder="纬度" :precision="4" />
            <el-input-number v-model="coordinates.longitude" :min="-180" :max="180" placeholder="经度" :precision="4" />
            <el-button :disabled="!capabilities.weather || busy || coordinates.latitude == null || coordinates.longitude == null" @click="getWeather">联网查天气</el-button>
            <div v-if="weather" class="tool-output">
              <p>数据时间：{{ weather.data.current?.time }}（{{ weather.data.timezone }}）</p>
              <p>气温 {{ weather.data.current?.temperature_2m }} °C · 湿度 {{ weather.data.current?.relative_humidity_2m }}% · 风速 {{ weather.data.current?.wind_speed_10m }} km/h · 降水 {{ weather.data.current?.precipitation }} mm</p>
              <p v-for="(date, index) in weather.data.daily?.time || []" :key="date">{{ date }}：{{ weather.data.daily.temperature_2m_min[index] }}～{{ weather.data.daily.temperature_2m_max[index] }} °C，降水 {{ weather.data.daily.precipitation_sum[index] }} mm</p>
              <a :href="weather.source_url" target="_blank" rel="noopener noreferrer">{{ weather.provider }}</a><p>{{ weather.note }}</p>
            </div>
          </el-card>
          <el-card shadow="never">
            <h3>权威资料检索 <el-tag :type="capabilities.web_search ? 'success' : 'info'">{{ capabilities.web_search ? '已配置' : '待配置搜索密钥' }}</el-tag></h3>
            <el-input v-model="searchQuery" maxlength="100" placeholder="例如：水稻稻瘟病 防治 浙江" />
            <el-button :disabled="!capabilities.web_search || busy || searchQuery.trim().length < 2" @click="search">联网查资料</el-button>
            <div v-for="item in searchResult.results || []" :key="item.url" class="tool-output"><a :href="item.url" target="_blank" rel="noopener noreferrer">{{ item.title }}</a><p>{{ item.snippet }}</p></div>
            <p v-if="searchResult.retrieved_at">查询时间：{{ searchResult.retrieved_at }}。{{ searchResult.note }}</p>
          </el-card>
          <el-card shadow="never">
            <h3>植物候选识别 <el-tag :type="capabilities.plant_vision_configured ? 'success' : 'info'">{{ capabilities.plant_vision_configured ? '已配置本地图文模型' : '待配置本地图文模型' }}</el-tag></h3>
            <p>上传图片后进行候选识别，调用本地图文服务。图片不会自动授权训练或进入专家审核队列，也不作为病虫害确诊。</p>
            <input type="file" accept="image/jpeg,image/png,image/webp" :disabled="busy" @change="uploadImage" />
            <el-button :disabled="!capabilities.plant_vision_configured || !submission.file_id || busy" @click="identifyPlant">识别已上传图片</el-button>
            <div v-if="plantResult.content" class="tool-output"><p>{{ plantResult.content }}</p><p>{{ plantResult.note }}</p></div>
          </el-card>
        </el-tab-pane>
        <el-tab-pane v-if="auth.isExpert" label="专家审核与导出" name="review">
          <p>优先处理低评分纠错和待标注图片。无法确认时请拒绝，不猜标签。通过的文字生成知识草稿，仍须到知识库审核发布。</p>
          <p><router-link to="/knowledge">前往知识库审核发布草稿</router-link></p>
          <el-button :disabled="busy" @click="checkIndex">检查已发布知识索引</el-button>
          <div v-if="indexStatus">
            <p>已发布 {{ indexStatus.published }} 条，当前版本已入索引 {{ indexStatus.ready }} 条，待同步 {{ indexStatus.pending }} 条。{{ indexStatus.note }}</p>
            <p v-for="item in indexStatus.items" :key="item.id">{{ item.title }} <el-button v-if="auth.isAdmin" text :disabled="busy" @click="retryIndex(item.id)">重试该条索引</el-button></p>
          </div>
          <el-button :disabled="busy" @click="loadQueue(0)">刷新待审核</el-button>
          <el-button :disabled="busy" @click="exportData('text')">导出已审核文字</el-button>
          <el-button :disabled="busy" @click="exportData('image')">导出已审核图片</el-button>
          <el-table :data="queue" empty-text="暂无待审核材料" @row-click="selectReview">
            <el-table-column prop="question" label="待核实问题" min-width="250" show-overflow-tooltip />
            <el-table-column label="复核顺序" width="130"><template #default="{ row }">{{ row.priority >= 100 ? '优先纠错' : row.kind === 'image' ? '图片标注' : '常规核实' }}</template></el-table-column>
            <el-table-column label="操作" width="90"><template #default><el-button text>审核</el-button></template></el-table-column>
          </el-table>
          <div class="pager"><el-button :disabled="queueOffset === 0 || busy" @click="loadQueue(-50)">上一页</el-button><el-button :disabled="queue.length < 50 || busy" @click="loadQueue(50)">下一页</el-button></div>
        </el-tab-pane>
      </el-tabs>
      <el-dialog v-model="reviewOpen" title="核实学习样本" width="min(700px, 94vw)">
        <template v-if="selected">
          <p>提交建议：{{ selected.proposed_answer || '未填写' }}</p>
          <img v-if="reviewImageUrl" :src="reviewImageUrl" alt="授权专家审核的图片" class="review-image" />
          <el-form label-position="top">
            <el-form-item label="去除个人信息后的问题或图片说明"><el-input v-model="reviewForm.question" type="textarea" maxlength="4000" /></el-form-item>
            <el-form-item label="作物"><el-input v-model="reviewForm.crop" maxlength="100" /></el-form-item>
            <el-form-item label="病虫害（健康图片可标为健康，无法确认请拒绝）"><el-input v-model="reviewForm.disease" maxlength="100" /></el-form-item>
            <el-form-item v-if="selected.kind === 'text'" label="核准答案"><el-input v-model="reviewForm.corrected_answer" type="textarea" :rows="5" maxlength="20000" /></el-form-item>
            <el-form-item :label="selected.kind === 'text' ? '核准答案依据链接（必填）' : '图片来源或核实依据链接（可选）'"><el-input v-model="reviewForm.source_url" maxlength="500" placeholder="https://..." /></el-form-item>
            <el-form-item label="审核说明"><el-input v-model="reviewForm.note" maxlength="2000" /></el-form-item>
            <el-checkbox v-model="reviewForm.privacy_checked">已核实内容、使用权与标签，已去除个人信息，允许导出使用。</el-checkbox>
          </el-form>
        </template>
        <template #footer><el-button :disabled="busy" @click="review('rejected')">拒绝</el-button><el-button type="primary" :disabled="busy || !reviewForm.privacy_checked" @click="review('approved')">核准并提交</el-button></template>
      </el-dialog>
    </main>
  </div>
</template>

<script setup lang="ts">
import { onMounted, onBeforeUnmount, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import AppTopbar from '@/components/AppTopbar.vue'
import { feedbackApi, fileApi, learningApi } from '@/api'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const tab = ref('memory'), busy = ref(false), reviewOpen = ref(false)
const memory = reactive({ enabled: false, region: '', crops: [] as string[], detail: 'normal' })
const submission = reactive({ kind: 'text', question: '', proposed_answer: '', feedback_id: '', file_id: '', consent: false })
const capabilities = reactive<any>({}), stats = reactive<any>({ counts: {} })
const mine = ref<any[]>([]), queue = ref<any[]>([]), feedbacks = ref<any[]>([])
const mineOffset = ref(0), queueOffset = ref(0), selected = ref<any>(null), reviewImageUrl = ref('')
const reviewForm = reactive({ expected_version: 1, question: '', corrected_answer: '', crop: '', disease: '', source_url: '', privacy_checked: false, note: '' })
const coordinates = reactive<{latitude: number | undefined; longitude: number | undefined}>({latitude: undefined, longitude: undefined})
const weather = ref<any>(null), searchQuery = ref(''), searchResult = ref<any>({}), plantResult = ref<any>({})
const indexStatus = ref<any>(null)
const statusName = (status: string) => ({ pending: '待审核', approved: '已核准', rejected: '已拒绝', withdrawn: '已撤回' }[status] || status)
async function perform(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  try { await action() } catch (error: any) { if (error !== 'cancel' && error !== 'close') ElMessage.error(error?.message || '操作未完成，请稍后重试') }
  finally { busy.value = false }
}
async function refresh() {
  const [myItems, counts] = await Promise.all([learningApi.mine(mineOffset.value), learningApi.stats()])
  mine.value = myItems; Object.assign(stats, counts)
  if (auth.isExpert) queue.value = await learningApi.reviewQueue('pending', queueOffset.value)
}
const saveMemory = () => perform(async () => { await learningApi.saveMemory(memory); ElMessage.success('记忆已保存') })
const clearMemory = () => perform(async () => { await learningApi.clearMemory(); Object.assign(memory, { enabled: false, region: '', crops: [], detail: 'normal' }); ElMessage.success('记忆已清除') })
const submit = () => perform(async () => {
  const data = await learningApi.submit({ ...submission, file_id: submission.kind === 'image' ? submission.file_id : null, feedback_id: submission.kind === 'text' ? submission.feedback_id || null : null })
  ElMessage.success(data.status === 'withdrawn' ? '该材料已撤回，请勿重复提交' : '已进入审核队列')
  submission.consent = false; await refresh(); tab.value = 'mine'
})
const uploadImage = (event: Event) => perform(async () => {
  const file = (event.target as HTMLInputElement).files?.[0]
  if (!file) return
  submission.file_id = ''; plantResult.value = {}
  const result = await fileApi.upload(file); submission.file_id = result.file_id
})
const withdraw = (row: any) => perform(async () => {
  await ElMessageBox.confirm('撤回后不再用于后续导出，关联知识草稿或条目将归档。已导出的副本需由持有人重新处理。', '撤回授权')
  await learningApi.withdraw(row.id); await refresh(); ElMessage.success('已撤回')
})
const loadMine = (delta: number) => perform(async () => { mineOffset.value = Math.max(0, mineOffset.value + delta); mine.value = await learningApi.mine(mineOffset.value) })
const loadQueue = (delta: number) => perform(async () => { queueOffset.value = Math.max(0, queueOffset.value + delta); queue.value = await learningApi.reviewQueue('pending', queueOffset.value) })
function releaseImage() { if (reviewImageUrl.value) URL.revokeObjectURL(reviewImageUrl.value); reviewImageUrl.value = '' }
const selectReview = (row: any) => perform(async () => {
  releaseImage(); selected.value = row
  Object.assign(reviewForm, { expected_version: row.version, question: row.question, corrected_answer: '', crop: '', disease: '', source_url: '', privacy_checked: false, note: '' })
  if (row.kind === 'image') reviewImageUrl.value = URL.createObjectURL(await learningApi.image(row.id))
  reviewOpen.value = true
})
const review = (decision: string) => perform(async () => { await learningApi.review(selected.value.id, { ...reviewForm, decision }); reviewOpen.value = false; releaseImage(); await refresh(); ElMessage.success('审核已保存') })
const exportData = (kind: string) => perform(async () => {
  const blob = await learningApi.export(kind), url = URL.createObjectURL(blob)
  const link = document.createElement('a'); link.href = url; link.download = `reviewed-${kind}.zip`; link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
})
const getWeather = () => perform(async () => { weather.value = await learningApi.weather(coordinates) })
const search = () => perform(async () => { searchResult.value = await learningApi.search(searchQuery.value) })
const identifyPlant = () => perform(async () => { plantResult.value = await learningApi.plant(submission.file_id) })
const checkIndex = () => perform(async () => { indexStatus.value = await learningApi.indexHealth() })
const retryIndex = (id: string) => perform(async () => {
  const result = await learningApi.retryIndex(id)
  if (!result.success) throw new Error('索引同步未完成，请检查服务状态后重试')
  indexStatus.value = await learningApi.indexHealth(); ElMessage.success('该条索引已更新')
})
onMounted(() => perform(async () => {
  const [saved, caps, feedback] = await Promise.all([learningApi.memory(), learningApi.capabilities(), feedbackApi.listMine()])
  Object.assign(memory, saved); Object.assign(capabilities, caps); feedbacks.value = feedback; await refresh()
}))
onBeforeUnmount(releaseImage)
</script>

<style scoped>
.learning-page { min-height: 100vh; background: #f5f8f4; }
main { max-width: 1100px; margin: auto; padding: 28px 20px 60px; }
h1 { color: #245b35; margin-bottom: 8px; }
p { color: #526159; line-height: 1.8; overflow-wrap: anywhere; }
.counts { display: flex; flex-wrap: wrap; gap: 12px; margin: 20px 0; }
.form { max-width: 740px; padding: 12px 0; }
.el-card { margin: 18px 0; }
.el-input-number { margin: 0 10px 12px 0; }
.tool-output { margin-top: 18px; white-space: pre-wrap; }
.review-image { max-width: 100%; max-height: 360px; object-fit: contain; }
.pager { margin-top: 18px; }
a { color: #287540; }
</style>
