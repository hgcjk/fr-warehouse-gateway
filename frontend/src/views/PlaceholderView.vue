<script setup lang="ts">
import { useRoute } from 'vue-router'

const route = useRoute()
</script>

<template>
  <el-empty :description="`${route.meta.title}页面将在第 ${route.meta.week} 周实现`" />
</template>
