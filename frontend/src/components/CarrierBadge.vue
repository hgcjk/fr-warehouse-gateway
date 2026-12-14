<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ carrier: string; service?: string | null }>()

const NAMES: Record<string, string> = {
  colissimo: 'Colissimo',
  mondial_relay: 'Mondial Relay',
  chronopost: 'Chronopost',
  dpd: 'DPD',
  gls: 'GLS',
}

// One hue per carrier; the badge itself is a translucent tint of it.
const HUES: Record<string, string> = {
  colissimo: '#f5b301',
  mondial_relay: '#c8455a',
  chronopost: '#2f6fe4',
  dpd: '#dc2f45',
  gls: '#1d73c9',
}

const name = computed(() => NAMES[props.carrier] ?? props.carrier)
const hue = computed(() => HUES[props.carrier] ?? '#7a8496')

/** Drop the carrier prefix from the service code: colissimo_home -> home. */
const serviceText = computed(() => {
  const service = props.service ?? ''
  const prefix = `${props.carrier}_`
  return service.startsWith(prefix) ? service.slice(prefix.length) : service
})
</script>

<template>
  <span class="carrier">
    <span
      class="carrier__badge"
      :style="{ '--hue': hue }"
    >{{ name }}</span>
    <span
      v-if="serviceText"
      class="carrier__service"
      :title="service ?? ''"
    >{{ serviceText }}</span>
  </span>
</template>

<style scoped>
.carrier {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  max-width: 100%;
}
.carrier__badge {
  display: inline-flex;
  align-items: center;
  height: 20px;
  padding: 0 8px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 500;
  white-space: nowrap;
  color: color-mix(in srgb, var(--hue) 70%, var(--app-text-primary));
  background: color-mix(in srgb, var(--hue) 14%, transparent);
}
.carrier__service {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--app-text-secondary);
  font-size: 12px;
}
</style>
