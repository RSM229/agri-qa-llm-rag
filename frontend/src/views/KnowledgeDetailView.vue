<template>
  <div class="page"><AppTopbar /><main class="body">
    <el-button text @click="router.back()"><el-icon><ArrowLeft /></el-icon> 返回知识库</el-button>
    <el-skeleton v-if="loading" :rows="8" animated />
    <el-result v-else-if="!item" icon="warning" title="知识条目不存在"><template #extra><el-button type="primary" @click="router.push('/knowledge')">返回知识库</el-button></template></el-result>
    <article v-else class="article">
      <header><div><el-tag>{{ item.category }}</el-tag><el-tag v-if="item.crop" type="success">{{ item.crop }}</el-tag><el-tag v-if="item.pest_disease" type="warning">{{ item.pest_disease }}</el-tag></div><h1>{{ item.title }}</h1><p>来源：{{ item.source || '未注明' }} · 作者：{{ item.author || '未知' }} · v{{ item.version }} · 浏览 {{ item.view_count }}</p></header>
      <el-alert title="知识内容仅用于农业生产参考，严重或不确定情况请咨询当地农技人员。" type="warning" show-icon :closable="false" />
      <div class="content">{{ item.content }}</div>
      <footer><el-button type="primary" @click="favorite"><el-icon><CollectionTag /></el-icon> 收藏知识</el-button><el-button v-if="item.source_url" tag="a" :href="safeSourceUrl" target="_blank">查看原始来源</el-button></footer>
    </article>
  </main></div>
</template>
<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { ArrowLeft, CollectionTag } from '@element-plus/icons-vue'
import AppTopbar from '@/components/AppTopbar.vue'
import { favoriteApi, knowledgeApi } from '@/api'
import type { Knowledge } from '@/types'
const route=useRoute(), router=useRouter(); const loading=ref(true); const item=ref<Knowledge|null>(null)
const safeSourceUrl=computed(()=>/^https?:\/\//i.test(item.value?.source_url||'')?item.value!.source_url:'#')
onMounted(async()=>{try{item.value=await knowledgeApi.get(String(route.params.id))}catch{ElMessage.error('知识条目加载失败')}finally{loading.value=false}})
const favorite=async()=>{if(!item.value)return;try{await favoriteApi.create({item_type:'knowledge',item_id:item.value.id,title:item.value.title,content:item.value.content,metadata:{crop:item.value.crop,pest_disease:item.value.pest_disease,source:item.value.source}});ElMessage.success('已加入收藏')}catch{ElMessage.error('收藏失败')}}
</script>
<style scoped>.page{min-height:100vh;background:var(--ag-bg)}.body{max-width:920px;margin:auto;padding:24px}.article{margin-top:14px;background:#fff;border-radius:14px;padding:30px;box-shadow:var(--ag-shadow-sm)}header div{display:flex;gap:8px}h1{margin:18px 0 8px;color:var(--ag-text)}header p{color:var(--ag-text-2);font-size:13px}.content{white-space:pre-wrap;line-height:1.9;color:#303633;margin:24px 0}footer{border-top:1px solid #eee;padding-top:20px}@media(max-width:640px){.body{padding:14px}.article{padding:20px}}</style>
