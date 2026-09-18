<template>
  <svg :width="sizeValue" :height="sizeValue" viewBox="0 0 32 32" role="img" aria-label="农业品牌标识">
    <!-- 左叶片 -->
    <path :fill="color" d="M15 14C9.2 14 5.6 10.2 4.6 4.6 11 4.6 15 8.6 15 14" />
    <!-- 右叶片 -->
    <path :fill="color" d="M17 14c5.8 0 9.4-3.8 10.4-9.4-6.4 0-10.4 4-10.4 9.4" />
    <!-- 主茎 -->
    <path :fill="color" d="M15.2 14h1.6v16.5a1 1 0 0 0 .6.93 1 1 0 0 0 .6-.93V14h-1.6z" />
    <!-- 土壤弧线 -->
    <path :fill="color" opacity="0.45" d="M4 30.6c3.2-1.9 20.8-1.9 24 0 .9.5-1.2 1.4-4.6 1.4H8.6c-3.4 0-5.5-.7-4.6-1.4z" />
  </svg>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(defineProps<{
  size?: number | string
  color?: string
}>(), {
  size: 28,
  color: 'currentColor',
})

const sizeValue = computed(() => (typeof props.size === 'number' ? `${props.size}px` : props.size))
</script>
