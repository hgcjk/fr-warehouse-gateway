<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { api } from '@/api/client'

const state = ref<'loading' | 'ok' | 'down'>('loading')
const version = ref('')

async function check() {
  state.value = 'loading'
  try {
    const { data, error } = await api.GET('/health')
    if (error || !data) throw new Error('health check failed')
    version.value = data.version
    state.value = data.status === 'ok' ? 'ok' : 'down'
  } catch {
    state.value = 'down'
  }
}

onMounted(check)
defineExpose({ check, state, version })
</script>

<template>
  <el-tooltip
    :content="state === 'ok' ? `后端 v${version}` : '点击重试'"
    placement="bottom"
  >
    <el-tag
      :type="state === 'ok' ? 'success' : state === 'down' ? 'danger' : 'info'"
      class="health"
      @click="check"
    >
      {{ state === 'ok' ? '后端正常' : state === 'down' ? '后端不可用' : '检查中…' }}
    </el-tag>
  </el-tooltip>
</template>

<style scoped>
.health {
  cursor: pointer;
}
</style>
