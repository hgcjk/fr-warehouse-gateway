<script setup lang="ts">
import { ElMessage, ElMessageBox } from 'element-plus'
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { api, errorMessage } from '@/api/client'
import type { components } from '@/api/schema'
import { useAuthStore } from '@/stores/auth'
import { useMerchantStore } from '@/stores/merchant'
import { openLabelPdf } from '@/utils/download'
import {
  alertTypeLabel,
  alertTypeTagType,
  orderStatusLabel,
  orderStatusTagType,
  trackingStatusLabel,
  trackingStatusTagType,
} from '@/utils/labels'

type AlertOut = components['schemas']['AlertOut']
type FallbackOptionOut = components['schemas']['FallbackOptionOut']
type ShipmentOut = components['schemas']['ShipmentOut']
type TrackingOut = components['schemas']['TrackingOut']

/** One maximal page is enough for the alerts of a single shipment. */
const ALERT_PAGE_SIZE = 100
const PARIS_TIME_ZONE = 'Europe/Paris'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const merchant = useMerchantStore()

const shipmentId = computed<number | null>(() => {
  const raw = route.params.id
  const text = Array.isArray(raw) ? raw[0] : raw
  const parsed = Number(text ?? '')
  return Number.isInteger(parsed) && parsed > 0 ? parsed : null
})

const shipment = ref<ShipmentOut | null>(null)
const history = ref<ShipmentOut[]>([])
const tracking = ref<TrackingOut | null>(null)
const alerts = ref<AlertOut[]>([])
const loading = ref(false)
const loadError = ref('')
const trackingError = ref('')
const alertsError = ref('')
const historyError = ref('')
const actionError = ref('')
const resolving = ref(false)
const refreshing = ref(false)
const cancelling = ref(false)
const fallbackKey = ref('')

let loadRun = 0

const alternatives = computed(() => shipment.value?.alternatives ?? [])
const sortedEvents = computed(() => {
  const events = tracking.value?.events ?? []
  return [...events].sort((left, right) => {
    const leftTime = Date.parse(left.occurred_at)
    const rightTime = Date.parse(right.occurred_at)
    if (Number.isNaN(leftTime)) {
      return 1
    }
    if (Number.isNaN(rightTime)) {
      return -1
    }
    return rightTime - leftTime
  })
})

async function loadShipment(id: number, run: number): Promise<ShipmentOut | null> {
  try {
    const { data, error } = await api.GET('/shipments/{shipment_id}', {
      params: { path: { shipment_id: id } },
    })
    if (run !== loadRun) {
      return null
    }
    if (error) {
      loadError.value = errorMessage(error)
      return null
    }
    shipment.value = data ?? null
    return shipment.value
  } catch (error) {
    if (run === loadRun) {
      loadError.value = errorMessage(error)
    }
    return null
  }
}

async function loadTracking(id: number, run: number): Promise<void> {
  try {
    const { data, error } = await api.GET('/shipments/{shipment_id}/tracking', {
      params: { path: { shipment_id: id } },
    })
    if (run !== loadRun) {
      return
    }
    if (error) {
      trackingError.value = errorMessage(error)
      return
    }
    tracking.value = data ?? null
  } catch (error) {
    if (run === loadRun) {
      trackingError.value = errorMessage(error)
    }
  }
}

async function loadAlerts(id: number, run: number): Promise<void> {
  try {
    const { data, error } = await api.GET('/alerts', {
      params: {
        query: {
          shipment_id: id,
          state: null,
          page: 1,
          page_size: ALERT_PAGE_SIZE,
        },
      },
    })
    if (run !== loadRun) {
      return
    }
    if (error) {
      alertsError.value = errorMessage(error)
      return
    }
    alerts.value = data?.items ?? []
  } catch (error) {
    if (run === loadRun) {
      alertsError.value = errorMessage(error)
    }
  }
}

async function loadHistory(orderId: number, run: number): Promise<void> {
  try {
    const { data, error } = await api.GET('/orders/{order_id}/shipments', {
      params: { path: { order_id: orderId } },
    })
    if (run !== loadRun) {
      return
    }
    if (error) {
      historyError.value = errorMessage(error)
      return
    }
    history.value = data ?? []
  } catch (error) {
    if (run === loadRun) {
      historyError.value = errorMessage(error)
    }
  }
}

async function loadAll(id: number): Promise<void> {
  const run = ++loadRun
  loading.value = true
  loadError.value = ''
  trackingError.value = ''
  alertsError.value = ''
  historyError.value = ''
  actionError.value = ''
  shipment.value = null
  history.value = []
  tracking.value = null
  alerts.value = []
  try {
    const [loadedShipment] = await Promise.all([
      loadShipment(id, run),
      loadTracking(id, run),
      loadAlerts(id, run),
    ])
    if (run === loadRun && loadedShipment !== null && typeof loadedShipment.order_id === 'number') {
      await loadHistory(loadedShipment.order_id, run)
    }
  } finally {
    if (run === loadRun) {
      loading.value = false
    }
  }
}

async function reload(id: number): Promise<void> {
  await loadAll(id)
}

function formatDateTime(value: string | null | undefined): string {
  if (!value) {
    return '—'
  }
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', { hour12: false })
}

function formatParisTime(value: string | null | undefined): string {
  if (!value) {
    return '—'
  }
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return value
  }
  return date.toLocaleString('zh-CN', {
    timeZone: PARIS_TIME_ZONE,
    hour12: false,
  })
}

function formatEur(value: string | null | undefined): string {
  return value ? `${value} €` : '—'
}

function optionKey(option: FallbackOptionOut): string {
  return `${option.carrier}/${option.service}`
}

function openLabel(): void {
  if (shipment.value !== null) {
    void openLabelPdf(shipment.value.id)
  }
}

async function resolveUnknown(): Promise<void> {
  const current = shipment.value
  if (current === null || resolving.value) {
    return
  }
  resolving.value = true
  actionError.value = ''
  try {
    const { data, error } = await api.POST('/shipments/{shipment_id}/resolve', {
      params: { path: { shipment_id: current.id } },
    })
    if (error) {
      actionError.value = errorMessage(error)
      return
    }
    if (!data) {
      return
    }
    ElMessage.success(
      data.status === 'unknown' ? '已核实，仍无法确定，请稍后重试' : '人工核实完成',
    )
    await reload(current.id)
  } catch (error) {
    actionError.value = errorMessage(error)
  } finally {
    resolving.value = false
  }
}

async function confirmFallback(option: FallbackOptionOut): Promise<void> {
  const current = shipment.value
  if (current === null || fallbackKey.value !== '') {
    return
  }
  fallbackKey.value = optionKey(option)
  actionError.value = ''
  try {
    const { data, error } = await api.POST(
      '/shipments/{shipment_id}/confirm-fallback',
      {
        params: { path: { shipment_id: current.id } },
        body: { carrier: option.carrier, service: option.service },
      },
    )
    if (error) {
      actionError.value = errorMessage(error)
      return
    }
    if (!data) {
      return
    }
    ElMessage.success(`已确认改用 ${option.carrier} / ${option.service_name}`)
    await reload(current.id)
  } catch (error) {
    actionError.value = errorMessage(error)
  } finally {
    fallbackKey.value = ''
  }
}

function isRateLimited(error: unknown): boolean {
  return (
    typeof error === 'object' &&
    error !== null &&
    (error as { code?: unknown }).code === 'rate_limited'
  )
}

async function refreshTracking(): Promise<void> {
  const current = shipment.value
  if (current === null || refreshing.value) {
    return
  }
  refreshing.value = true
  trackingError.value = ''
  try {
    const { data, error } = await api.POST(
      '/shipments/{shipment_id}/tracking/refresh',
      { params: { path: { shipment_id: current.id } } },
    )
    if (error) {
      if (isRateLimited(error)) {
        ElMessage.warning('刷新太频繁，请稍后再试')
      } else {
        trackingError.value = errorMessage(error)
      }
      return
    }
    if (data) {
      tracking.value = data
      ElMessage.success('轨迹已刷新')
    }
    await loadShipment(current.id, loadRun)
  } catch (error) {
    trackingError.value = errorMessage(error)
  } finally {
    refreshing.value = false
  }
}

async function cancelShipment(): Promise<void> {
  const current = shipment.value
  if (current === null || cancelling.value) {
    return
  }
  let reason = ''
  try {
    const { value } = await ElMessageBox.prompt(
      '作废后该运单不可恢复；如需重新发货，请在作废后重新出单。',
      '作废运单',
      {
        confirmButtonText: '确认作废',
        cancelButtonText: '取消',
        type: 'warning',
        inputPlaceholder: '请输入作废原因',
        inputValidator: (value: string) =>
          value.trim() !== '' ? true : '请填写作废原因',
      },
    )
    reason = value.trim()
  } catch {
    return
  }

  cancelling.value = true
  actionError.value = ''
  try {
    const { data, error } = await api.POST('/shipments/{shipment_id}/cancel', {
      params: { path: { shipment_id: current.id } },
      body: { reason },
    })
    if (error) {
      actionError.value = errorMessage(error)
      return
    }
    if (!data) {
      return
    }
    ElMessage.success('运单已作废')
    await reload(current.id)
  } catch (error) {
    actionError.value = errorMessage(error)
  } finally {
    cancelling.value = false
  }
}

/** Open the quote page for a new shipment, prefilled with the order's parcel data. */
async function reissue(): Promise<void> {
  const orderRef = shipment.value?.order_ref ?? ''
  if (orderRef === '') {
    return
  }
  const query: Record<string, string> = { order_ref: orderRef }
  try {
    const { data } = await api.GET('/orders', {
      params: {
        query: { merchant_code: merchant.currentCode, q: orderRef, page: 1, page_size: 100 },
      },
    })
    const found = (data?.items ?? []).find((item) => item.order_ref === orderRef)
    if (found !== undefined) {
      query.weight_kg = found.weight_kg
      query.postcode = found.postcode
      if (found.length_cm !== null) {
        query.length_cm = found.length_cm
      }
      if (found.width_cm !== null) {
        query.width_cm = found.width_cm
      }
      if (found.height_cm !== null) {
        query.height_cm = found.height_cm
      }
    }
  } catch {
    // Prefill is best effort: the quote page still opens with the order reference.
  }
  void router.push({ name: 'quotes', query })
}

watch(
  shipmentId,
  (id) => {
    if (id === null) {
      loadRun += 1
      loading.value = false
      shipment.value = null
      tracking.value = null
      alerts.value = []
      loadError.value = '无效的包裹编号'
      return
    }
    void loadAll(id)
  },
  { immediate: true },
)
</script>

<template>
  <div
    v-loading="loading"
    class="shipment-detail"
  >
    <el-alert
      v-if="loadError"
      :title="loadError"
      type="error"
      :closable="false"
      show-icon
    />

    <template v-else-if="shipment">
      <el-card>
        <template #header>
          <div class="card-head">
            <span>包裹详情</span>
            <span class="muted">{{ shipment.reference }}</span>
          </div>
        </template>

        <el-descriptions
          :column="2"
          border
          class="info"
        >
          <el-descriptions-item label="订单号">
            {{ shipment.order_ref }}
          </el-descriptions-item>
          <el-descriptions-item label="参考号">
            {{ shipment.reference }}
          </el-descriptions-item>
          <el-descriptions-item label="渠道 / 服务">
            {{ shipment.carrier }} / {{ shipment.service }}
          </el-descriptions-item>
          <el-descriptions-item label="状态">
            <el-tag
              :type="orderStatusTagType(shipment.status)"
              size="small"
            >
              {{ orderStatusLabel(shipment.status) }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="跟踪号">
            <span>{{ shipment.tracking_number ?? '—' }}</span>
            <el-tag
              v-if="shipment.tracking_status"
              :type="trackingStatusTagType(shipment.tracking_status)"
              size="small"
              effect="plain"
              class="tracking-tag"
            >
              {{ trackingStatusLabel(shipment.tracking_status) }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="价格">
            {{ formatEur(shipment.price_eur) }}
          </el-descriptions-item>
          <el-descriptions-item
            label="降级原因"
            :span="2"
          >
            {{ shipment.fallback_reason ?? '—' }}
          </el-descriptions-item>
          <el-descriptions-item
            label="最后错误"
            :span="2"
          >
            {{ shipment.last_error ?? '—' }}
          </el-descriptions-item>
          <el-descriptions-item label="创建时间">
            {{ formatDateTime(shipment.created_at) }}
          </el-descriptions-item>
          <el-descriptions-item label="更新时间">
            {{ formatDateTime(shipment.updated_at) }}
          </el-descriptions-item>
          <el-descriptions-item
            v-if="shipment.status === 'cancelled'"
            label="作废原因"
            :span="2"
          >
            {{ shipment.cancel_reason ?? '—' }}
          </el-descriptions-item>
          <el-descriptions-item
            v-if="shipment.status === 'cancelled'"
            label="作废人"
          >
            {{ shipment.cancelled_by ?? '—' }}
          </el-descriptions-item>
          <el-descriptions-item
            v-if="shipment.status === 'cancelled'"
            label="作废时间"
          >
            {{ formatDateTime(shipment.cancelled_at) }}
          </el-descriptions-item>
        </el-descriptions>
      </el-card>

      <el-card>
        <div class="actions">
          <el-button
            v-if="shipment.label_url"
            type="primary"
            @click="openLabel"
          >
            下载面单
          </el-button>
          <el-button
            v-if="auth.canOperate && shipment.status === 'unknown'"
            type="warning"
            :loading="resolving"
            @click="resolveUnknown"
          >
            人工核实
          </el-button>
          <el-button
            v-if="
              auth.canOperate &&
                (shipment.status === 'created' || shipment.status === 'failed')
            "
            type="danger"
            plain
            :loading="cancelling"
            @click="cancelShipment"
          >
            作废
          </el-button>
          <el-button
            v-if="auth.canOperate && shipment.status === 'cancelled'"
            type="primary"
            plain
            @click="reissue"
          >
            重新出单
          </el-button>
          <span
            v-if="!auth.canOperate"
            class="muted"
          >
            只读账号可查看包裹与面单，不能处理异常
          </span>
        </div>

        <el-alert
          v-if="actionError"
          :title="actionError"
          type="error"
          :closable="false"
          show-icon
          class="action-error"
        />

        <div
          v-if="alternatives.length > 0"
          class="alternatives"
        >
          <p>可改用的备选渠道：</p>
          <el-table
            :data="alternatives"
            size="small"
            border
          >
            <el-table-column
              prop="carrier"
              label="渠道"
              min-width="110"
            />
            <el-table-column
              prop="service_name"
              label="服务"
              min-width="140"
            />
            <el-table-column
              label="价格 €"
              width="110"
              align="right"
            >
              <template #default="{ row }">
                {{ formatEur(row.price_eur) }}
              </template>
            </el-table-column>
            <el-table-column
              label="差价 €"
              width="110"
              align="right"
            >
              <template #default="{ row }">
                {{ row.extra_eur }}
              </template>
            </el-table-column>
            <el-table-column
              v-if="auth.canOperate"
              label="操作"
              width="110"
            >
              <template #default="{ row }">
                <el-button
                  type="primary"
                  size="small"
                  :loading="fallbackKey === optionKey(row)"
                  :disabled="fallbackKey !== '' && fallbackKey !== optionKey(row)"
                  @click="confirmFallback(row)"
                >
                  改用它
                </el-button>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </el-card>

      <el-card v-if="typeof shipment.order_id === 'number'">
        <template #header>
          <div class="card-head">
            <span>运单历史</span>
            <span class="muted">共 {{ history.length }} 条</span>
          </div>
        </template>

        <el-alert
          v-if="historyError"
          :title="historyError"
          type="error"
          :closable="false"
          show-icon
        />
        <template v-else>
          <el-table
            v-if="history.length > 0"
            :data="history"
            size="small"
            border
          >
            <el-table-column
              label="运单号"
              width="90"
            >
              <template #default="{ row }">
                #{{ row.id }}
              </template>
            </el-table-column>
            <el-table-column
              label="状态"
              width="100"
            >
              <template #default="{ row }">
                <el-tag
                  :type="orderStatusTagType(row.status)"
                  size="small"
                >
                  {{ orderStatusLabel(row.status) }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column
              label="渠道 / 服务"
              min-width="160"
            >
              <template #default="{ row }">
                {{ row.carrier }} / {{ row.service }}
              </template>
            </el-table-column>
            <el-table-column
              label="跟踪号"
              min-width="150"
            >
              <template #default="{ row }">
                {{ row.tracking_number ?? '—' }}
              </template>
            </el-table-column>
            <el-table-column
              label="价格 €"
              width="100"
              align="right"
            >
              <template #default="{ row }">
                {{ formatEur(row.price_eur) }}
              </template>
            </el-table-column>
            <el-table-column
              label="创建时间"
              width="180"
            >
              <template #default="{ row }">
                {{ formatDateTime(row.created_at) }}
              </template>
            </el-table-column>
            <el-table-column
              label="作废时间"
              width="180"
            >
              <template #default="{ row }">
                {{ formatDateTime(row.cancelled_at) }}
              </template>
            </el-table-column>
            <el-table-column
              label="作废原因"
              min-width="160"
              show-overflow-tooltip
            >
              <template #default="{ row }">
                {{ row.cancel_reason ?? '—' }}
              </template>
            </el-table-column>
          </el-table>
          <el-empty
            v-else
            description="暂无运单历史"
            :image-size="80"
          />
        </template>
      </el-card>

      <el-card>
        <template #header>
          <div class="card-head">
            <span>轨迹时间线</span>
            <div class="head-actions">
              <span class="muted">时间为欧洲巴黎时间</span>
              <el-button
                v-if="
                  auth.canOperate &&
                    shipment.status === 'created' &&
                    shipment.tracking_number
                "
                type="primary"
                size="small"
                plain
                :loading="refreshing"
                @click="refreshTracking"
              >
                刷新轨迹
              </el-button>
            </div>
          </div>
        </template>

        <el-alert
          v-if="trackingError"
          :title="trackingError"
          type="error"
          :closable="false"
          show-icon
        />

        <template v-else>
          <el-descriptions
            v-if="tracking"
            :column="3"
            size="small"
            border
            class="tracking-summary"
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
              {{ formatParisTime(tracking.last_polled_at) }}
            </el-descriptions-item>
          </el-descriptions>

          <el-timeline
            v-if="sortedEvents.length > 0"
            class="timeline"
          >
            <el-timeline-item
              v-for="(event, index) in sortedEvents"
              :key="`${event.occurred_at}-${event.code}-${index}`"
              :timestamp="formatParisTime(event.occurred_at)"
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
            description="暂无轨迹"
            :image-size="80"
          />
        </template>
      </el-card>

      <el-card>
        <template #header>
          <span>该包裹的告警</span>
        </template>

        <el-alert
          v-if="alertsError"
          :title="alertsError"
          type="error"
          :closable="false"
          show-icon
        />
        <template v-else>
          <el-table
            v-if="alerts.length > 0"
            :data="alerts"
            size="small"
            border
          >
            <el-table-column
              label="类型"
              width="130"
            >
              <template #default="{ row }">
                <el-tag
                  :type="alertTypeTagType(row.alert_type)"
                  size="small"
                >
                  {{ alertTypeLabel(row.alert_type) }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column
              label="状态"
              width="100"
            >
              <template #default="{ row }">
                {{ row.state === 'open' ? '未解决' : '已解决' }}
              </template>
            </el-table-column>
            <el-table-column
              prop="detail"
              label="说明"
              min-width="240"
              show-overflow-tooltip
            />
            <el-table-column
              label="打开时间"
              width="180"
            >
              <template #default="{ row }">
                {{ formatDateTime(row.opened_at) }}
              </template>
            </el-table-column>
            <el-table-column
              label="解决时间"
              width="180"
            >
              <template #default="{ row }">
                {{ formatDateTime(row.resolved_at) }}
              </template>
            </el-table-column>
          </el-table>
          <el-empty
            v-else
            description="暂无告警"
            :image-size="80"
          />
        </template>
      </el-card>
    </template>
  </div>
</template>

<style scoped>
.shipment-detail {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-height: 200px;
}
.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.head-actions {
  display: flex;
  align-items: center;
  gap: 12px;
}
.info {
  margin-top: 4px;
}
.muted {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.tracking-tag {
  margin-left: 8px;
}
.actions {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.action-error {
  margin-top: 12px;
}
.alternatives {
  margin-top: 16px;
}
.alternatives p {
  margin: 0 0 8px;
  color: var(--el-text-color-regular);
}
.tracking-summary {
  margin-bottom: 20px;
}
.timeline {
  margin-top: 8px;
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
