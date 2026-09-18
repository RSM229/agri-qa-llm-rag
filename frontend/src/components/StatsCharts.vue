<template>
  <div class="stats-charts">
    <el-row :gutter="20">
      <el-col :span="24" :lg="12">
        <el-card class="chart-card">
          <template #header><h4>知识条目分类分布</h4></template>
          <div ref="knowledgeChartEl" class="chart-box"></div>
        </el-card>
      </el-col>
      <el-col :span="24" :lg="12">
        <el-card class="chart-card">
          <template #header><h4>用户角色分布</h4></template>
          <div ref="roleChartEl" class="chart-box"></div>
        </el-card>
      </el-col>
      <el-col :span="24" :lg="12">
        <el-card class="chart-card">
          <template #header><h4>用户反馈评分分布</h4></template>
          <div ref="ratingChartEl" class="chart-box"></div>
        </el-card>
      </el-col>
      <el-col :span="24" :lg="12">
        <el-card class="chart-card">
          <template #header><h4>反馈问题分类分布</h4></template>
          <div ref="feedbackChartEl" class="chart-box"></div>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, onBeforeUnmount, watch, nextTick } from 'vue'
import * as echarts from 'echarts/core'
import { BarChart, PieChart } from 'echarts/charts'
import {
  TitleComponent,
  TooltipComponent,
  GridComponent,
  LegendComponent,
} from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { ECharts } from 'echarts/core'

echarts.use([
  BarChart,
  PieChart,
  TitleComponent,
  TooltipComponent,
  GridComponent,
  LegendComponent,
  CanvasRenderer,
])

const props = defineProps<{
  systemStats: Record<string, any>
  feedbackStats: Record<string, any>
}>()

const knowledgeChartEl = ref<HTMLElement | null>(null)
const roleChartEl = ref<HTMLElement | null>(null)
const ratingChartEl = ref<HTMLElement | null>(null)
const feedbackChartEl = ref<HTMLElement | null>(null)

let charts: ECharts[] = []
let resizeHandler: (() => void) | null = null

const categoryLabels: Record<string, string> = {
  disease: '病害',
  pest: '虫害',
  crop: '作物',
  prevention: '预防',
  treatment: '防治',
  monitoring: '监测',
  query: '问题解答',
  message: '公告/文件',
  source: '资料',
  concept: '概念',
  entity: '词条',
}

const roleLabels: Record<string, string> = {
  admin: '管理员',
  expert: '专家',
  user: '普通用户',
}

const ratingLabels = ['1分', '2分', '3分', '4分', '5分']

function renderCharts() {
  if (!knowledgeChartEl.value || !roleChartEl.value || !ratingChartEl.value || !feedbackChartEl.value) return

  disposeCharts()

  const knowledge = props.systemStats?.knowledge_by_category || {}
  renderBarChart(knowledgeChartEl.value, '知识条目数', knowledge, categoryLabels)

  const roles = props.systemStats?.users_by_role || {}
  renderPieChart(roleChartEl.value, '用户角色', roles, roleLabels, ['#2f9e5f', '#e6a23c', '#409eff'])

  const ratings = props.feedbackStats?.by_rating || {}
  renderBarChart(ratingChartEl.value, '反馈数', ratings, undefined, ratingLabels)

  const feedbackCat = props.feedbackStats?.by_category || {}
  renderPieChart(feedbackChartEl.value, '反馈类别', feedbackCat, undefined, ['#409eff', '#e6a23c', '#f56c6c', '#2f9e5f', '#8fbff5', '#f2c97d'])
}

function renderBarChart(el: HTMLElement, unit: string, data: Record<string, number>, nameMap?: Record<string, string>, valueLabels?: string[]) {
  const chart = echarts.init(el)
  let keys = Object.keys(data)
  let labels: string[]
  if (nameMap) {
    labels = keys.map((k) => nameMap[k] || k)
  } else if (valueLabels) {
    labels = keys.map((k) => valueLabels[Number(k) - 1] || `${k}分`)
  } else {
    labels = keys
  }
  const values = keys.map((k) => data[k] || 0)
  chart.setOption({
    tooltip: { trigger: 'axis' },
    grid: { left: 40, right: 20, top: 24, bottom: 36 },
    xAxis: {
      type: 'category',
      data: labels,
      axisLabel: { interval: 0 },
      splitLine: { show: false },
    },
    yAxis: { type: 'value', minInterval: 1 },
    series: [
      {
        name: unit,
        type: 'bar',
        data: values,
        barWidth: '45%',
        itemStyle: {
          borderRadius: [4, 4, 0, 0],
          color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
            { offset: 0, color: '#47b881' },
            { offset: 1, color: '#2f9e5f' },
          ]),
        },
      },
    ],
  })
  charts.push(chart)
}

function renderPieChart(el: HTMLElement, _name: string, data: Record<string, number>, nameMap?: Record<string, string>, colors?: string[]) {
  const chart = echarts.init(el)
  const items = Object.entries(data).map(([k, v]) => ({
    name: nameMap?.[k] || k,
    value: v,
  }))
  chart.setOption({
    tooltip: { trigger: 'item', formatter: '{b}: {c} ({d}%)' },
    legend: { bottom: 0, type: 'scroll' },
    color: colors,
    series: [
      {
        name: '数量',
        type: 'pie',
        radius: ['38%', '65%'],
        center: ['50%', '45%'],
        avoidLabelOverlap: true,
        itemStyle: { borderRadius: 6, borderColor: '#fff', borderWidth: 2 },
        label: { show: true, formatter: '{b}: {c}' },
        data: items,
      },
    ],
  })
  charts.push(chart)
}

function disposeCharts() {
  charts.forEach((c) => c.dispose())
  charts = []
}

function handleResize() {
  charts.forEach((c) => c.resize())
}

onMounted(async () => {
  await nextTick()
  renderCharts()
  resizeHandler = () => handleResize()
  window.addEventListener('resize', resizeHandler)
})

watch(
  () => [props.systemStats, props.feedbackStats],
  async () => {
    await nextTick()
    renderCharts()
  }
)

onBeforeUnmount(() => {
  if (resizeHandler) window.removeEventListener('resize', resizeHandler)
  disposeCharts()
})
</script>

<style scoped>
.chart-card { margin-bottom: 20px; }
.chart-card h4 { margin: 0; font-size: 15px; }
.chart-box { height: 280px; width: 100%; }

@media (max-width: 768px) {
  .chart-box { height: 240px; }
}
</style>