<script setup lang="ts">
import { ElMessage } from 'element-plus'
import { ref } from 'vue'

import AppIcon from '@/components/AppIcon.vue'

const props = defineProps<{ text: string }>()

const copied = ref(false)
let timer: ReturnType<typeof setTimeout> | undefined

async function copy(): Promise<void> {
  try {
    await navigator.clipboard.writeText(props.text)
    copied.value = true
    clearTimeout(timer)
    timer = setTimeout(() => {
      copied.value = false
    }, 1500)
  } catch {
    ElMessage.error('复制失败，请手动选择文本')
  }
}
</script>

<template>
  <button
    type="button"
    class="copy-btn"
    :class="{ 'is-copied': copied }"
    :title="copied ? '已复制' : '复制'"
    :aria-label="copied ? '已复制' : `复制 ${text}`"
    @click.stop="copy"
  >
    <AppIcon
      :name="copied ? 'check' : 'copy'"
      :size="14"
    />
  </button>
</template>

<style scoped>
.copy-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  padding: 0;
  border: none;
  border-radius: 5px;
  background: transparent;
  color: var(--app-text-muted);
  cursor: pointer;
}
.copy-btn:hover {
  color: var(--app-brand);
  background: var(--app-brand-soft);
}
.copy-btn.is-copied {
  color: var(--app-success);
}
</style>
