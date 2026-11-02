<template>
  <div class="knowledge-page">
    <AppTopbar />
    <div class="page-body">
      <div class="page-header">
        <div>
          <h1><el-icon><Reading /></el-icon> 农业知识库</h1>
          <p>专业的农业病虫害知识库，支持分类浏览、搜索和管理</p>
          <p v-if="authStore.isExpert">新增和修改的已发布知识需由管理员重建后用于问答；撤回、删除及旧版本会停止用于新的检索。</p>
        </div>
        <el-button v-if="authStore.isExpert" type="primary" @click="showCreateDialog = true">
          <el-icon><Plus /></el-icon> 新增知识
        </el-button>
      </div>

    <!-- 搜索筛选栏 -->
    <el-card class="filter-card">
      <el-form :inline="true" :model="filters" class="filter-form">
        <el-form-item label="关键词">
          <el-input v-model="filters.keyword" placeholder="标题、内容、病虫害名称" clearable style="width: 250px" @keyup.enter="loadKnowledge" />
        </el-form-item>
        <el-form-item label="分类">
          <el-select v-model="filters.category" placeholder="全部分类" clearable style="width: 180px">
            <el-option v-for="c in categories.categories" :key="c" :label="categoryLabel(c)" :value="c" />
          </el-select>
        </el-form-item>
        <el-form-item label="作物">
          <el-select v-model="filters.crop" placeholder="全部作物" clearable style="width: 180px" filterable>
            <el-option v-for="c in categories.crops" :key="c" :label="c" :value="c" />
          </el-select>
        </el-form-item>
        <el-form-item label="病虫害">
          <el-select v-model="filters.pest_disease" placeholder="全部病虫害" clearable style="width: 180px" filterable>
            <el-option v-for="p in categories.pest_diseases" :key="p" :label="p" :value="p" />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button @click="loadKnowledge"><el-icon><Search /></el-icon> 搜索</el-button>
          <el-button @click="resetFilters"><el-icon><Refresh /></el-icon> 重置</el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <!-- 知识列表 -->
    <el-card>
      <div v-if="loading" class="loading-state">
        <el-icon class="loading-icon"><Loading /></el-icon>
        <span>加载中...</span>
      </div>

      <div v-else-if="knowledgeList.length === 0" class="empty-state">
        <el-icon class="empty-icon"><Reading /></el-icon>
        <p>暂无知识数据</p>
        <el-button v-if="authStore.isExpert" type="primary" @click="showCreateDialog = true">新增第一条知识</el-button>
      </div>

      <div v-else class="knowledge-list">
        <div v-for="k in knowledgeList" :key="k.id" class="knowledge-item" @click="viewDetail(k)">
          <div class="knowledge-main">
            <h4>{{ k.title }}</h4>
            <div class="knowledge-meta">
              <el-tag size="small" :type="getCategoryType(k.category)">{{ categoryLabel(k.category) }}</el-tag>
              <el-tag size="small" v-if="k.crop">{{ k.crop }}</el-tag>
              <el-tag size="small" v-if="k.pest_disease">{{ k.pest_disease }}</el-tag>
              <el-tag size="small" :type="getStatusType(k.status)">{{ statusLabel(k.status) }}</el-tag>
            </div>
            <p class="knowledge-content">{{ contentPreview(k.content) }}</p>
            <div class="knowledge-footer">
              <span>来源: {{ k.source || '未知' }}</span>
              <span>浏览: {{ k.view_count }}</span>
              <span>版本: v{{ k.version }}</span>
              <span>更新: {{ formatDate(k.updated_at) }}</span>
            </div>
          </div>
          <div class="knowledge-actions" v-if="authStore.isExpert">
            <el-button size="small" text @click.stop="editKnowledge(k)"><el-icon><Edit /></el-icon> 编辑</el-button>
            <el-button size="small" text type="danger" @click.stop="deleteKnowledge(k.id)"><el-icon><Delete /></el-icon> 删除</el-button>
          </div>
        </div>

        <!-- 分页 -->
        <el-pagination
          v-if="total > pageSize"
          background
          layout="prev, pager, next, total"
          :total="total"
          :page-size="pageSize"
          @current-change="handlePageChange"
        />
      </div>
    </el-card>

    <!-- 新增/编辑弹窗 -->
    <el-dialog v-model="showCreateDialog" :title="editingKnowledge ? '编辑知识' : '新增知识'" width="700px" :fullscreen="false">
      <el-form :model="knowledgeForm" label-width="100px" ref="knowledgeFormRef">
        <el-form-item label="标题" prop="title">
          <el-input v-model="knowledgeForm.title" placeholder="请输入标题" />
        </el-form-item>
        <el-form-item label="分类" prop="category">
          <el-select v-model="knowledgeForm.category" placeholder="请选择分类" style="width: 100%">
            <el-option v-for="c in categories.categories" :key="c" :label="categoryLabel(c)" :value="c" />
          </el-select>
        </el-form-item>
        <el-form-item label="作物" prop="crop">
          <el-select v-model="knowledgeForm.crop" placeholder="请选择或输入作物" filterable clearable style="width: 100%">
            <el-option v-for="c in categories.crops" :key="c" :label="c" :value="c" />
          </el-select>
        </el-form-item>
        <el-form-item label="病虫害" prop="pest_disease">
          <el-input v-model="knowledgeForm.pest_disease" placeholder="请输入病虫害名称" clearable />
        </el-form-item>
        <el-form-item label="来源" prop="source">
          <el-input v-model="knowledgeForm.source" placeholder="知识来源（书籍、网站、专家等）" />
        </el-form-item>
        <el-form-item label="来源链接" prop="source_url">
          <el-input v-model="knowledgeForm.source_url" placeholder="参考资料链接" />
        </el-form-item>
        <el-form-item label="作者" prop="author">
          <el-input v-model="knowledgeForm.author" placeholder="作者/整理人" />
        </el-form-item>
        <el-form-item label="状态" prop="status">
          <el-select v-model="knowledgeForm.status" placeholder="请选择状态" style="width: 100%">
            <el-option label="草稿" value="draft" />
            <el-option label="已发布" value="published" />
            <el-option label="已归档" value="archived" />
          </el-select>
        </el-form-item>
        <el-form-item label="内容" prop="content">
          <el-input type="textarea" v-model="knowledgeForm.content" :rows="10" placeholder="请输入知识内容，支持Markdown格式" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showCreateDialog = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitKnowledge">保存</el-button>
      </template>
    </el-dialog>

    <!-- 详情弹窗 -->
    <el-dialog v-model="showDetailDialog" :title="detailKnowledge?.title || '知识详情'" width="800px">
      <div v-if="detailKnowledge" class="knowledge-detail">
        <div class="detail-meta">
          <el-tag :type="getCategoryType(detailKnowledge.category)">{{ categoryLabel(detailKnowledge.category) }}</el-tag>
          <el-tag v-if="detailKnowledge.crop">{{ detailKnowledge.crop }}</el-tag>
          <el-tag v-if="detailKnowledge.pest_disease">{{ detailKnowledge.pest_disease }}</el-tag>
          <el-tag :type="getStatusType(detailKnowledge.status)">{{ statusLabel(detailKnowledge.status) }}</el-tag>
        </div>
        <div class="detail-info">
          <p><strong>来源：</strong>{{ detailKnowledge.source || '未知' }}</p>
          <p v-if="safeSourceUrl(detailKnowledge.source_url)"><strong>链接：</strong><a :href="safeSourceUrl(detailKnowledge.source_url)" target="_blank" rel="noopener noreferrer">{{ detailKnowledge.source_url }}</a></p>
          <p><strong>作者：</strong>{{ detailKnowledge.author || '未知' }}</p>
          <p><strong>版本：</strong>v{{ detailKnowledge.version }}</p>
          <p><strong>更新时间：</strong>{{ formatDate(detailKnowledge.updated_at) }}</p>
        </div>
        <el-divider />
        <div class="detail-content" v-html="formatContent(detailKnowledge.content)"></div>
        <el-divider v-if="authStore.isExpert && knowledgeVersions.length" />
        <div v-if="authStore.isExpert && knowledgeVersions.length" class="version-history">
          <h4>历史版本</h4>
          <div v-for="version in knowledgeVersions" :key="version.id" class="version-row">
            <span>v{{ version.version }} · {{ formatDate(version.created_at) }}</span>
            <el-button size="small" type="warning" @click="restoreVersion(version)">恢复</el-button>
          </div>
        </div>
      </div>
      <template #footer>
        <el-button @click="showDetailDialog = false">关闭</el-button>
        <el-button type="primary" @click="editKnowledge(detailKnowledge!)">编辑</el-button>
      </template>
    </el-dialog>

    <!-- 导入弹窗 -->
    <el-dialog v-model="showImportDialog" title="批量导入知识" width="600px">
      <div class="import-options">
        <el-radio-group v-model="importType">
          <el-radio value="json">JSON/JSONL 文件导入</el-radio>
          <el-radio value="directory">服务器目录导入（需管理员权限）</el-radio>
        </el-radio-group>
        
        <div v-if="importType === 'json'">
          <el-upload
            class="import-uploader"
            action="#"
            :auto-upload="false"
            :on-change="handleImportFileChange"
            :before-remove="() => true"
            list-type="text"
            :file-list="importFileList"
            accept=".json,.jsonl"
          >
            <el-button size="small">选择文件</el-button>
            <template #tip>
              <div class="el-upload__tip">支持 .json 和 .jsonl 格式</div>
            </template>
          </el-upload>
        </div>
        
        <div v-if="importType === 'directory'">
          <el-form :model="importForm" label-width="100px">
            <el-form-item label="目录路径">
              <el-input v-model="importForm.directory" placeholder="服务器绝对路径，如 /data/knowledge" />
            </el-form-item>
            <el-form-item label="分类">
              <el-select v-model="importForm.category" placeholder="请选择分类" style="width: 100%">
                <el-option v-for="c in categories.categories" :key="c" :label="c" :value="c" />
              </el-select>
            </el-form-item>
            <el-form-item label="作物">
              <el-input v-model="importForm.crop" placeholder="可选：指定作物" />
            </el-form-item>
            <el-form-item label="病虫害">
              <el-input v-model="importForm.pest_disease" placeholder="可选：指定病虫害" />
            </el-form-item>
            <el-form-item label="来源">
              <el-input v-model="importForm.source" placeholder="数据来源标识" />
            </el-form-item>
          </el-form>
        </div>
      </div>
      <template #footer>
        <el-button @click="showImportDialog = false">取消</el-button>
        <el-button type="primary" :loading="importing" @click="doImport">开始导入</el-button>
      </template>
    </el-dialog>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { knowledgeApi } from '@/api'
import { Reading, Plus, Search, Refresh, Edit, Delete, Loading } from '@element-plus/icons-vue'
import AppTopbar from '@/components/AppTopbar.vue'
import DOMPurify from 'dompurify'
import { marked } from 'marked'

const authStore = useAuthStore()
const route = useRoute()

const loading = ref(false)
const knowledgeList = ref<any[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = 20
const categories = ref<{ categories: string[]; crops: string[]; pest_diseases: string[] }>({ categories: [], crops: [], pest_diseases: [] })

const filters = reactive({
  keyword: '',
  category: '',
  crop: '',
  pest_disease: '',
  status: authStore.isExpert ? '' : 'published',
})

const showCreateDialog = ref(false)
const showDetailDialog = ref(false)
const showImportDialog = ref(false)
const editingKnowledge = ref<any>(null)
const detailKnowledge = ref<any>(null)
const knowledgeVersions = ref<any[]>([])
const submitting = ref(false)
const importing = ref(false)
const importType = ref('json')
const importFileList = ref<File[]>([])
const importForm = reactive({
  directory: '',
  category: '',
  crop: '',
  pest_disease: '',
  source: '',
})

const knowledgeForm = reactive({
  id: '',
  title: '',
  content: '',
  category: '',
  crop: '',
  pest_disease: '',
  source: '',
  source_url: '',
  author: '',
  status: 'draft',
})

const knowledgeFormRef = ref<any>(null)

onMounted(async () => {
  const initialKeyword = route.query.keyword
  if (typeof initialKeyword === 'string') filters.keyword = initialKeyword
  await loadCategories()
  await loadKnowledge()
})

const loadCategories = async () => {
  try {
    const res = await knowledgeApi.getCategories()
    categories.value = res
  } catch (error) {
    console.error('加载分类失败:', error)
  }
}

const loadKnowledge = async () => {
  loading.value = true
  try {
    const res = await knowledgeApi.list({
      ...filters,
      skip: (page.value - 1) * pageSize,
      limit: pageSize,
    })
    knowledgeList.value = res
    // 获取总数（这里简化处理）
    total.value = res.length < pageSize ? (page.value - 1) * pageSize + res.length : page.value * pageSize + 1
  } catch (error) {
    console.error('加载知识失败:', error)
    ElMessage.error('加载失败')
  } finally {
    loading.value = false
  }
}

const handlePageChange = (p: number) => {
  page.value = p
  loadKnowledge()
}

const resetFilters = () => {
  filters.keyword = ''
  filters.category = ''
  filters.crop = ''
  filters.pest_disease = ''
  filters.status = authStore.isExpert ? '' : 'published'
  page.value = 1
  loadKnowledge()
}

const viewDetail = async (k: any) => {
  detailKnowledge.value = k
  knowledgeVersions.value = []
  showDetailDialog.value = true
  if (authStore.isExpert) {
    try { knowledgeVersions.value = await knowledgeApi.versions(k.id) } catch { /* 版本历史不可用不影响详情 */ }
  }
}

const restoreVersion = async (version: any) => {
  if (!detailKnowledge.value) return
  try {
    await ElMessageBox.confirm(`确定恢复到 v${version.version} 吗？当前内容会自动保存为新版本。`, '恢复版本', { type: 'warning' })
    const restored = await knowledgeApi.restoreVersion(detailKnowledge.value.id, version.id, detailKnowledge.value.version)
    detailKnowledge.value = restored
    knowledgeVersions.value = await knowledgeApi.versions(restored.id)
    await loadKnowledge()
    ElMessage.success('版本已恢复')
  } catch {}
}

const editKnowledge = (k: any) => {
  editingKnowledge.value = k
  knowledgeForm.id = k.id
  knowledgeForm.title = k.title
  knowledgeForm.content = k.content
  knowledgeForm.category = k.category
  knowledgeForm.crop = k.crop
  knowledgeForm.pest_disease = k.pest_disease
  knowledgeForm.source = k.source
  knowledgeForm.source_url = k.source_url
  knowledgeForm.author = k.author
  knowledgeForm.status = k.status
  showCreateDialog.value = true
  showDetailDialog.value = false
}

const deleteKnowledge = async (id: string) => {
  try {
    await ElMessageBox.confirm('确定删除该知识吗？', '提示', { type: 'warning' })
    await knowledgeApi.delete(id)
    ElMessage.success('删除成功')
    loadKnowledge()
  } catch {}
}

const submitKnowledge = async () => {
  try {
    await knowledgeFormRef.value?.validate()
  } catch {
    return
  }

  submitting.value = true
  try {
    if (editingKnowledge.value) {
      await knowledgeApi.update(knowledgeForm.id, { ...knowledgeForm, expected_version: editingKnowledge.value.version })
      ElMessage.success('更新成功，已发布内容需管理员重建后用于问答')
    } else {
      await knowledgeApi.create(knowledgeForm)
      ElMessage.success('创建成功，已发布内容需管理员重建后用于问答')
    }
    showCreateDialog.value = false
    resetForm()
    loadKnowledge()
  } catch (error) {
    console.error('保存失败:', error)
    ElMessage.error('保存失败')
  } finally {
    submitting.value = false
  }
}

const resetForm = () => {
  editingKnowledge.value = null
  knowledgeForm.id = ''
  knowledgeForm.title = ''
  knowledgeForm.content = ''
  knowledgeForm.category = ''
  knowledgeForm.crop = ''
  knowledgeForm.pest_disease = ''
  knowledgeForm.source = ''
  knowledgeForm.source_url = ''
  knowledgeForm.author = ''
  knowledgeForm.status = 'draft'
  knowledgeFormRef.value?.resetFields()
}

const handleImportFileChange = (file: any) => {
  importFileList.value = [file.raw]
}

const doImport = async () => {
  if (importType.value === 'json') {
    if (!importFileList.value.length) {
      ElMessage.warning('请选择文件')
      return
    }
    importing.value = true
    try {
      const file = importFileList.value[0]
      const res = await knowledgeApi.importJson(file)
      ElMessage[res.result.failed ? 'warning' : 'success'](`保存完成: 成功 ${res.result.successful}, 失败 ${res.result.failed}；已发布内容待管理员重建后用于问答`)
      showImportDialog.value = false
      importFileList.value = []
      loadKnowledge()
    } catch (error) {
      console.error('导入失败:', error)
      ElMessage.error('导入失败')
    } finally {
      importing.value = false
    }
  } else {
    if (!importForm.directory) {
      ElMessage.warning('请输入目录路径')
      return
    }
    importing.value = true
    try {
      const res = await knowledgeApi.bulkImport(importForm)
      ElMessage[res.result.failed ? 'warning' : 'success'](`保存完成: 成功 ${res.result.successful}, 失败 ${res.result.failed}；已发布内容待管理员重建后用于问答`)
      showImportDialog.value = false
      loadKnowledge()
    } catch (error) {
      console.error('导入失败:', error)
      ElMessage.error('导入失败')
    } finally {
      importing.value = false
    }
  }
}

const formatDate = (dateStr: string) => {
  return new Date(dateStr).toLocaleDateString('zh-CN')
}

const getCategoryType = (cat: string) => {
  const types: Record<string, 'success' | 'warning' | 'danger' | 'info' | 'primary'> = {
    disease: 'danger', pest: 'warning', crop: 'success', treatment: 'primary', prevention: 'info',
  }
  return types[cat] || 'info'
}

const categoryLabel = (category: string) => ({
  disease: '病害', pest: '虫害', crop: '作物', treatment: '防治',
  prevention: '预防', source: '资料来源', general: '综合知识',
} as Record<string, string>)[category] || category

const statusLabel = (status: string) => ({
  published: '已发布', draft: '草稿', archived: '已归档',
} as Record<string, string>)[status] || status

const getStatusType = (status: string) => {
  const types: Record<string, 'success' | 'warning' | 'danger' | 'info'> = {
    published: 'success', draft: 'warning', archived: 'info',
  }
  return types[status] || 'info'
}

const formatContent = (content: string) => {
  const readable = content
    .replace(/^原始文件：.*$/gm, '')
    .replace(/\[\[([^\]]+)\]\]/g, (_match, path: string) => path.split('/').pop()?.replace(/_[a-f0-9]+_摘要$/, '') || path)
  return DOMPurify.sanitize(marked.parse(readable, { async: false }) as string)
}

const contentPreview = (content: string) => {
  const readable = content.replace(/<!--[^]*?-->/g, '')
  const document = new DOMParser().parseFromString(formatContent(readable), 'text/html')
  const text = (document.body.textContent || '').replace(/\s+/g, ' ').trim()
  return text.length > 120 ? `${text.slice(0, 120)}...` : text
}

// B7-2：来源链接只放行 http/https，其余协议（javascript:/data: 等）一律不渲染为可点链接。
const safeSourceUrl = (url?: string) => {
  if (!url) return ''
  try {
    const parsed = new URL(url)
    return (parsed.protocol === 'http:' || parsed.protocol === 'https:') ? url : ''
  } catch {
    return ''
  }
}
</script>

<style scoped>
.knowledge-page { min-height: 100vh; background: var(--ag-bg); }
.page-body { max-width: 1400px; margin: 0 auto; padding: 24px 20px; }
.page-header { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 22px; flex-wrap: wrap; gap: 16px; }
.page-header h1 { font-size: 22px; color: var(--ag-text); margin: 0 0 6px; display: flex; align-items: center; gap: 8px; }
.page-header p { color: var(--ag-text-2); margin: 0; font-size: 13.5px; }

.filter-card { margin-bottom: 20px; }
.filter-form { display: flex; flex-wrap: wrap; gap: 16px; align-items: flex-end; }

.loading-state { display: flex; justify-content: center; align-items: center; padding: 40px; gap: 8px; color: var(--ag-text-3); }
.loading-icon { font-size: 24px; color: var(--ag-primary); animation: spin 1s linear infinite; }
@keyframes spin { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }

.empty-state { text-align: center; padding: 40px; color: var(--ag-text-3); }
.empty-icon { font-size: 48px; margin-bottom: 16px; color: #d9d9d9; }
.empty-state p { margin: 0 0 16px; }

.knowledge-list { display: flex; flex-direction: column; gap: 12px; }
.knowledge-item { display: flex; justify-content: space-between; align-items: flex-start; padding: 16px; border: 1px solid var(--ag-border); border-radius: var(--ag-radius-sm); cursor: pointer; transition: all 0.2s; gap: 16px; background: var(--ag-surface); }
.knowledge-item:hover { border-color: var(--ag-primary); box-shadow: var(--ag-shadow-sm); }
.knowledge-main { flex: 1; min-width: 0; }
.knowledge-main h4 { margin: 0 0 8px; font-size: 16px; color: var(--ag-text); }
.knowledge-meta { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 8px; }
.knowledge-content { margin: 0 0 8px; font-size: 13px; color: var(--ag-text-2); line-height: 1.6; overflow: hidden; text-overflow: ellipsis; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
.knowledge-footer { display: flex; flex-wrap: wrap; gap: 16px; font-size: 11px; color: var(--ag-text-3); }
.knowledge-actions { flex-shrink: 0; display: flex; flex-direction: column; gap: 4px; }

.knowledge-detail { max-height: 60vh; overflow-y: auto; }
.detail-meta { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 16px; }
.detail-info { margin-bottom: 16px; font-size: 13px; color: #666; }
.detail-info p { margin: 4px 0; }
.detail-content { line-height: 1.8; font-size: 14px; }
.detail-content p { margin: 0 0 12px; }
.detail-content strong { color: var(--ag-primary); }

.import-options { padding: 8px 0; }
.import-uploader { margin-top: 16px; }
</style>
