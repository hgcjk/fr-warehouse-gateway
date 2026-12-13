<script setup lang="ts">
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
</script>

<template>
  <el-card>
    <h3>欢迎，{{ auth.user?.username }}</h3>
    <p>右上角标签显示后端 <code>GET /health</code> 的结果。</p>
    <p>比价、订单页面在第 2 周接入，异常看板在第 3 周。</p>
  </el-card>
</template>
