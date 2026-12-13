<script setup lang="ts">
import { ElMessage } from 'element-plus'
import { computed, ref, watch } from 'vue'

import { api, errorMessage } from '@/api/client'
import type { components } from '@/api/schema'
import { useAuthStore } from '@/stores/auth'
import { trackingStatusLabel, trackingStatusTagType } from '@/utils/labels'

type TrackingOut = components['schemas']['TrackingOut']

const props = defineProps<{
  modelValue: boolean
  shipmentId: number | null
}>()

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
}>()

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value),
})

const auth = useAuthStore()
const tracking = ref<TrackingOut | null>(null)
const loading = ref(false)
const loadError = ref('')
const refreshing = ref(false)
let loadRun = 0

function isRateLimited(error: unknown): boolean {
  return (
    typeof error === 'object' &&
    error !== null &&
    (error as { code?: unknown }).code === 'rate_limited'
  )
}

async function refreshTracking(): Promise<void> {
  const shipmentId = props.shipmentId
  if (shipmentId === null || refreshing.value) {
    return
  }
  refreshing.value = true
  loadError.value = ''
  try {
    const { data, error } = await api.POST(
      '/shipments/{shipment_id}/tracking/refresh',
      { params: { path: { shipment_id: shipmentId } } },
    )
    if (error) {
      if (isRateLimited(error)) {
        ElMessage.warning('刷新太频繁，请稍后再试')
      } else {
        loadError.value = errorMessage(error)
      }
      return
    }
    if (data) {
      tracking.value = data
      ElMessage.success('轨迹已刷新')
    }
  } catch (error) {
    loadError.value = errorMessage(error)
  } finally {
    refreshing.value = false
  }
}

function formatDateTime(value: string | null | undefined): string {
  if (!value) {
    return '—'
  }
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', { hour12: false })
}

async function loadTracking(shipmentId: number): Promise<void> {
  const run = ++loadRun
  tracking.value = null
  loadError.value = ''
  loading.value = true
  try {
    const { data, error } = await api.GET('/shipments/{shipment_id}/tracking', {
      params: { path: { shipment_id: shipmentId } },
    })
    if (run !== loadRun) {
      return
    }
    if (error) {
      loadError.value = errorMessage(error)
      return
    }
    tracking.value = data ?? null
  } catch (error) {
    if (run !== loadRun) {
      return
    }
    loadError.value = errorMessage(error)
  } finally {
    if (run === loadRun) {
      loading.value = false
    }
  }
}

watch(
  () => [props.modelValue, props.shipmentId] as const,
  ([open, shipmentId]) => {
    if (open && shipmentId !== null) {
      void loadTracking(shipmentId)
      return
    }
    loadRun += 1
    tracking.value = null
    loadError.value = ''
    loading.value = false
    refreshing.value = false
  },
  { immediate: true },
)
</script>

<template>
  <el-drawer
    v-model="visible"
    size="520px"
  >
    <template #header>
      <div class="drawer-head">
        <span>轨迹</span>
        <el-button
          v-if="auth.canOperate && tracking?.tracking_number"
          type="primary"
          size="small"
          :loading="refreshing"
          @click="refreshTracking"
        >
          刷新轨迹
        </el-button>
      </div>
    </template>
    <div
      v-loading="loading"
      class="tracking-body"
    >
      <el-alert
        v-if="loadError"
        :title="loadError"
        type="error"
        :closable="false"
        show-icon
      />

      <template v-else-if="tracking">
        <el-descriptions
          :column="1"
          size="small"
          border
        >
          <el-descriptions-item label="跟踪号">
            {{ tracking.tracking_number ?? '—' }}
          </el-descriptions-item>
          <el-descriptions-item label="当前状态">
            <el-tag
              :type="trackingStatusTagType(tracking.tracking_status)"
              size="small"
            >
              {{ trackingStatusLabel(tracking.tracking_status) }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="上次查询时间">
            {{ formatDateTime(tracking.last_polled_at) }}
          </el-descriptions-item>
        </el-descriptions>

        <el-timeline
          v-if="tracking.events.length > 0"
          class="timeline"
        >
          <el-timeline-item
            v-for="(event, index) in tracking.events"
            :key="`${event.occurred_at}-${event.code}-${index}`"
            :timestamp="formatDateTime(event.occurred_at)"
            placement="top"
          >
            <div class="event-line">
              <el-tag
                :type="trackingStatusTagType(event.status)"
                size="small"
                effect="plain"
              >
                {{ trackingStatusLabel(event.status) }}
              </el-tag>
              <span class="event-label">{{ event.label }}</span>
            </div>
          </el-timeline-item>
        </el-timeline>
        <el-empty
          v-else
          description="暂无轨迹（定时任务每 10 分钟查询一次）"
          :image-size="80"
        />
      </template>

      <el-empty
        v-else-if="!loading"
        description="暂无轨迹（定时任务每 10 分钟查询一次）"
        :image-size="80"
      />
    </div>
  </el-drawer>
</template>

<style scoped>
.tracking-body {
  min-height: 160px;
}
.drawer-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  font-size: 16px;
  font-weight: 600;
}
.timeline {
  margin-top: 20px;
}
.event-line {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.event-label {
  color: var(--el-text-color-regular);
}
</style>
