<template><div class="page"><el-result icon="warning" title="页面不存在" sub-title="您访问的地址不存在或已经移动"><template #extra><el-button type="primary" @click="$router.push('/')">返回问答首页</el-button><el-button @click="$router.back()">返回上一页</el-button></template></el-result></div></template>
<style scoped>.page{min-height:100vh;display:grid;place-items:center;background:var(--ag-bg)}</style>
