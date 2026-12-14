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
    :content="state === 'ok' ? `后端正常 · v${version}` : state === 'down' ? '后端不可用，点击重试' : '检查中…'"
    placement="bottom"
  >
    <button
      type="button"
      class="health"
      :class="`is-${state}`"
      :aria-label="state === 'ok' ? '后端正常' : state === 'down' ? '后端不可用' : '检查中'"
      @click="check"
    >
      <span class="health__dot" />
      <span class="health__text">{{ state === 'ok' ? '在线' : state === 'down' ? '离线' : '检查中' }}</span>
    </button>
  </el-tooltip>
</template>

<style scoped>
.health {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 28px;
  padding: 0 10px;
  border: none;
  border-radius: 999px;
  background: transparent;
  color: var(--app-text-secondary);
  font-size: 12px;
  cursor: pointer;
}
.health:hover {
  background: var(--app-bg-elevated);
}
.health__dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--app-text-muted);
}
.is-ok .health__dot {
  background: var(--app-success);
  box-shadow: 0 0 0 3px var(--app-success-soft);
}
.is-down .health__dot {
  background: var(--app-danger);
  box-shadow: 0 0 0 3px var(--app-danger-soft);
}
.is-down {
  color: var(--app-danger);
}
</style>
