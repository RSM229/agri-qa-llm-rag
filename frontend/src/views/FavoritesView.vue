<template>
  <div class="favorites-page">
    <AppTopbar />

    <div class="page-body">
      <div class="page-header">
        <h2><el-icon><CollectionTag /></el-icon> 我的收藏</h2>
        <p>管理您收藏的回答、知识与诊断记录</p>
      </div>

      <div class="filter-bar">
        <el-radio-group v-model="filterType" @change="onFilterChange">
          <el-radio-button value="">全部</el-radio-button>
          <el-radio-button value="message">回答</el-radio-button>
          <el-radio-button value="knowledge">知识</el-radio-button>
          <el-radio-button value="diagnosis">诊断</el-radio-button>
        </el-radio-group>
      </div>

      <div v-loading="loading" class="favorites-list">
        <el-empty v-if="!loading && favorites.length === 0" description="暂无收藏" />
        <el-card v-for="item in favorites" :key="item.id" class="favorite-card" shadow="hover">
          <div class="card-head">
            <el-tag size="small" :type="typeTag(item.item_type)">{{ typeLabel(item.item_type) }}</el-tag>
            <span class="card-time">{{ formatTime(item.created_at) }}</span>
          </div>
          <h4 v-if="item.title">{{ item.title }}</h4>
          <p class="card-content">{{ item.content }}</p>
          <div class="card-actions">
            <el-button size="small" text @click="copy(item.content)">
              <el-icon><CopyDocument /></el-icon> 复制
            </el-button>
            <el-button size="small" text type="danger" @click="remove(item.id)">
              <el-icon><Delete /></el-icon> 删除
            </el-button>
          </div>
        </el-card>
      </div>

      <div v-if="favorites.length > 0 || page > 1" class="pagination-bar">
        <el-button size="small" :disabled="page === 1" @click="prevPage">上一页</el-button>
        <span class="page-indicator">第 {{ page }} 页</span>
        <el-button size="small" :disabled="!hasMore" @click="nextPage">下一页</el-button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { CollectionTag, CopyDocument, Delete } from '@element-plus/icons-vue'
import { favoriteApi } from '@/api'
import type { Favorite } from '@/types'
import AppTopbar from '@/components/AppTopbar.vue'

const loading = ref(false)
const favorites = ref<Favorite[]>([])
const filterType = ref('')
const page = ref(1)
const pageSize = 10
const hasMore = ref(false)

const typeLabel = (t: string) => ({ message: '回答', knowledge: '知识', diagnosis: '诊断' } as Record<string, string>)[t] || t
const typeTag = (t: string) => ({ message: 'success', knowledge: 'warning', diagnosis: 'info' } as Record<string, any>)[t] || ''

const loadFavorites = async () => {
  loading.value = true
  try {
    // B7-11：分页读取，后端默认上限 50，前端按页取更小的 10 条。
    const res = await favoriteApi.list(filterType.value || undefined, (page.value - 1) * pageSize, pageSize)
    favorites.value = res
    hasMore.value = res.length === pageSize
  } catch {
    ElMessage.error('加载收藏失败')
  } finally {
    loading.value = false
  }
}

const onFilterChange = () => {
  page.value = 1
  loadFavorites()
}

const prevPage = () => {
  if (page.value > 1) {
    page.value -= 1
    loadFavorites()
  }
}

const nextPage = () => {
  if (hasMore.value) {
    page.value += 1
    loadFavorites()
  }
}

const remove = async (id: string) => {
  try {
    await ElMessageBox.confirm('确定删除该收藏吗？', '提示', { type: 'warning' })
    await favoriteApi.remove(id)
    favorites.value = favorites.value.filter(f => f.id !== id)
    ElMessage.success('已删除')
  } catch {}
}

const copy = async (content: string) => {
  try {
    await navigator.clipboard.writeText(content)
    ElMessage.success('已复制')
  } catch {
    ElMessage.error('复制失败')
  }
}

const formatTime = (s: string) => new Date(s).toLocaleString('zh-CN')

onMounted(loadFavorites)
</script>

<style scoped>
.favorites-page { min-height: 100vh; background: var(--ag-bg); }
.page-body { max-width: 900px; margin: 0 auto; padding: 24px 20px; }
.page-header { margin-bottom: 18px; }
.page-header h2 { display: flex; align-items: center; gap: 8px; color: var(--ag-text); font-size: 22px; margin: 0 0 4px; }
.page-header p { color: var(--ag-text-2); font-size: 13.5px; margin: 0; }
.filter-bar { margin-bottom: 16px; }
.favorites-list { display: flex; flex-direction: column; gap: 12px; }
.favorite-card { border-radius: var(--ag-radius); }
.favorite-card .card-head { display: flex; justify-content: space-between; align-items: center; }
.card-time { font-size: 12px; color: var(--ag-text-3); }
.favorite-card h4 { margin: 8px 0; color: var(--ag-text); }
.card-content { color: var(--ag-text-2); line-height: 1.6; white-space: pre-wrap; max-height: 160px; overflow: hidden; }
.card-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 8px; }
.pagination-bar { display: flex; align-items: center; justify-content: center; gap: 12px; margin-top: 18px; }
.page-indicator { font-size: 13px; color: var(--ag-text-2); }
</style>
