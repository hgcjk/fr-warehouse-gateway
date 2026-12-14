<script setup lang="ts">
import AppIcon from '@/components/AppIcon.vue'
import { useTheme } from '@/composables/useTheme'

const { isDark, toggle } = useTheme()
</script>

<template>
  <button
    type="button"
    class="icon-btn"
    :title="isDark ? '切换到日间模式' : '切换到夜间模式'"
    :aria-label="isDark ? '切换到日间模式' : '切换到夜间模式'"
    @click="toggle"
  >
    <AppIcon
      :name="isDark ? 'sun' : 'moon'"
      :size="17"
    />
  </button>
</template>

<style scoped>
.icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  padding: 0;
  border: 1px solid var(--app-border);
  border-radius: 8px;
  background: var(--app-bg-surface);
  color: var(--app-text-secondary);
  cursor: pointer;
  transition:
    color 0.15s,
    border-color 0.15s;
}
.icon-btn:hover {
  color: var(--app-text-primary);
  border-color: var(--app-border-strong);
}
</style>
