<script setup lang="ts">
import { ElMessage } from 'element-plus'
import { computed, onBeforeUnmount, ref, watch } from 'vue'

import { api, errorMessage } from '@/api/client'
import type { components } from '@/api/schema'
import { useAuthStore } from '@/stores/auth'
import { useMerchantStore } from '@/stores/merchant'
import { openLabelPdf } from '@/utils/download'

type FallbackOptionOut = components['schemas']['FallbackOptionOut']
type OrderOut = components['schemas']['OrderOut']
type PickupPointOut = components['schemas']['PickupPointOut']
type QuoteOut = components['schemas']['QuoteOut']
type ShipmentCreate = components['schemas']['ShipmentCreate']
type ShipmentOut = components['schemas']['ShipmentOut']
type ShipmentStatus = ShipmentOut['status']

const props = defineProps<{
  modelValue: boolean
  quote: QuoteOut | null
  /** Order to preselect when the dialog opens (from the orders -> quote flow). */
  orderRef?: string | null
}>()

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
}>()

const DELIVERY_LABELS: Record<QuoteOut['delivery_mode'], string> = {
  home: '送货上门',
  pickup: '自提点',
}

const STATUS_LABELS: Record<ShipmentStatus, string> = {
  pending: '处理中',
  creating: '处理中',
  created: '已出单',
  failed: '失败',
  unknown: '待核实',
  cancelled: '已作废',
}

type TagType = 'success' | 'warning' | 'info' | 'danger'

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value),
})

const auth = useAuthStore()
const merchant = useMerchantStore()

const orders = ref<OrderOut[]>([])
const ordersLoading = ref(false)
const ordersError = ref('')
const selectedOrderRef = ref('')
const preselectHint = ref('')

const pickupPoints = ref<PickupPointOut[]>([])
const pickupLoading = ref(false)
const pickupError = ref('')
const selectedPickupPointId = ref('')

const submitting = ref(false)
const submitError = ref('')
const fallbackKey = ref('')
const shipment = ref<ShipmentOut | null>(null)

const isPickup = computed(() => props.quote?.delivery_mode === 'pickup')
const selectedOrder = computed(
  () => orders.value.find((order) => order.order_ref === selectedOrderRef.value) ?? null,
)
const alternatives = computed(() => shipment.value?.alternatives ?? [])
const canSubmit = computed(() => {
  if (!props.quote || submitting.value || shipment.value !== null) {
    return false
  }
  if (selectedOrder.value === null) {
    return false
  }
  if (isPickup.value) {
    if (pickupLoading.value || pickupError.value !== '' || pickupPoints.value.length === 0) {
      return false
    }
    return selectedPickupPointId.value !== ''
  }
  return true
})

let idempotencyKey = ''
let pollTimer: ReturnType<typeof setTimeout> | null = null
let sleepResolve: (() => void) | null = null
let pollRun = 0
let pickupRequest = 0
let ordersRequest = 0

function formatEur(value: string): string {
  const [whole = '0', fraction = ''] = value.split('.')
  return `${whole}.${(fraction + '00').slice(0, 2)}`
}

function optionKey(option: FallbackOptionOut): string {
  return `${option.carrier}/${option.service}`
}

function statusLabel(status: ShipmentStatus): string {
  return STATUS_LABELS[status] ?? status
}

function statusType(status: ShipmentStatus): TagType {
  if (status === 'created') {
    return 'success'
  }
  if (status === 'failed') {
    return 'danger'
  }
  if (status === 'unknown') {
    return 'warning'
  }
  return 'info'
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => {
    sleepResolve = resolve
    pollTimer = setTimeout(() => {
      pollTimer = null
      sleepResolve = null
      resolve()
    }, ms)
  })
}

function cancelPolling() {
  pollRun += 1
  if (pollTimer !== null) {
    clearTimeout(pollTimer)
    pollTimer = null
  }
  if (sleepResolve !== null) {
    const resolve = sleepResolve
    sleepResolve = null
    resolve()
  }
}

function reset() {
  cancelPolling()
  pickupRequest += 1
  ordersRequest += 1
  orders.value = []
  ordersLoading.value = false
  ordersError.value = ''
  selectedOrderRef.value = ''
  preselectHint.value = ''
  pickupPoints.value = []
  pickupLoading.value = false
  pickupError.value = ''
  selectedPickupPointId.value = ''
  submitting.value = false
  submitError.value = ''
  fallbackKey.value = ''
  shipment.value = null
  idempotencyKey = crypto.randomUUID()
}

async function loadOrders() {
  const requestId = ++ordersRequest
  const merchantCode = merchant.currentCode
  if (merchantCode === '') {
    orders.value = []
    ordersError.value = '暂无可用商户，请刷新页面重试'
    return
  }
  ordersLoading.value = true
  ordersError.value = ''
  try {
    const { data, error } = await api.GET('/orders', {
      params: {
        query: {
          merchant_code: merchantCode,
          status: 'none',
          page_size: 100,
        },
      },
    })
    if (requestId !== ordersRequest) {
      return
    }
    if (error) {
      ordersError.value = errorMessage(error)
      return
    }
    orders.value = data?.items ?? []
    selectPreselectedOrder()
  } catch (error) {
    if (requestId === ordersRequest) {
      ordersError.value = errorMessage(error)
    }
  } finally {
    if (requestId === ordersRequest) {
      ordersLoading.value = false
    }
  }
}

/** Select the order sent from the orders page, or explain why it is missing. */
function selectPreselectedOrder() {
  const requested = props.orderRef?.trim() ?? ''
  if (requested === '') {
    return
  }
  if (orders.value.some((order) => order.order_ref === requested)) {
    selectedOrderRef.value = requested
    preselectHint.value = ''
    void loadPickupPoints()
    return
  }
  preselectHint.value = `订单 ${requested} 不在待出单列表（可能已出单或已被占用）`
}

async function loadPickupPoints() {
  const requestId = ++pickupRequest
  selectedPickupPointId.value = ''
  pickupPoints.value = []
  pickupError.value = ''
  const order = selectedOrder.value
  if (!isPickup.value || !props.quote || !order) {
    pickupLoading.value = false
    return
  }

  pickupLoading.value = true
  try {
    const { data, error } = await api.GET('/pickup-points', {
      params: {
        query: {
          carrier: props.quote.carrier,
          postcode: order.postcode,
        },
      },
    })
    if (requestId !== pickupRequest) {
      return
    }
    if (error) {
      pickupError.value = errorMessage(error)
      return
    }
    pickupPoints.value = data ?? []
  } catch (error) {
    if (requestId !== pickupRequest) {
      return
    }
    pickupError.value = errorMessage(error)
  } finally {
    if (requestId === pickupRequest) {
      pickupLoading.value = false
    }
  }
}

function onOrderChange() {
  void loadPickupPoints()
}

async function pollShipment(id: number) {
  cancelPolling()
  const token = ++pollRun
  for (let attempt = 0; attempt < 15; attempt += 1) {
    await sleep(2000)
    if (token !== pollRun) {
      return
    }
    try {
      const { data, error } = await api.GET('/shipments/{shipment_id}', {
        params: { path: { shipment_id: id } },
      })
      if (token !== pollRun) {
        return
      }
      if (error || !data) {
        if (error) {
          submitError.value = errorMessage(error)
        }
        return
      }
      shipment.value = data
      if (data.status === 'created') {
        ElMessage.success('出单成功')
        return
      }
      if (data.status === 'failed') {
        return
      }
    } catch (error) {
      if (token !== pollRun) {
        return
      }
      submitError.value = errorMessage(error)
      return
    }
  }
  ElMessage.warning('出单仍在处理中，请稍后到订单页查看')
}

function handleResponse(data: ShipmentOut) {
  if (data.status === 'created') {
    ElMessage.success('出单成功')
    return
  }
  if (data.status === 'failed') {
    return
  }
  ElMessage.info('出单处理中，正在查询结果…')
  void pollShipment(data.id)
}

async function submit() {
  const quote = props.quote
  const order = selectedOrder.value
  if (!canSubmit.value || !quote || !order) {
    return
  }

  submitting.value = true
  submitError.value = ''
  try {
    const body: ShipmentCreate = {
      merchant_code: merchant.currentCode,
      order_ref: order.order_ref,
      carrier: quote.carrier,
      service: quote.service,
      pickup_point_id: isPickup.value ? selectedPickupPointId.value : null,
    }
    const { data, error } = await api.POST('/shipments', {
      params: { header: { 'Idempotency-Key': idempotencyKey } },
      body,
    })
    if (error) {
      submitError.value = errorMessage(error)
      return
    }
    if (!data) {
      return
    }
    shipment.value = data
    handleResponse(data)
  } catch (error) {
    submitError.value = errorMessage(error)
  } finally {
    submitting.value = false
  }
}

async function chooseFallback(option: FallbackOptionOut) {
  if (!shipment.value || fallbackKey.value !== '') {
    return
  }

  const shipmentId = shipment.value.id
  fallbackKey.value = optionKey(option)
  submitError.value = ''
  try {
    const { data, error } = await api.POST('/shipments/{shipment_id}/confirm-fallback', {
      params: { path: { shipment_id: shipmentId } },
      body: { carrier: option.carrier, service: option.service },
    })
    if (error) {
      submitError.value = errorMessage(error)
      return
    }
    if (!data) {
      return
    }
    shipment.value = data
    handleResponse(data)
  } catch (error) {
    submitError.value = errorMessage(error)
  } finally {
    fallbackKey.value = ''
  }
}

function openLabel() {
  if (shipment.value !== null) {
    void openLabelPdf(shipment.value.id)
  }
}

watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      reset()
      void loadOrders()
    } else {
      cancelPolling()
    }
  },
)

watch(
  () => merchant.currentCode,
  () => {
    if (props.modelValue) {
      void loadOrders()
    }
  },
)

onBeforeUnmount(cancelPolling)
</script>

<template>
  <el-dialog
    v-model="visible"
    title="出单"
    width="720px"
    :close-on-click-modal="false"
  >
    <div
      v-if="quote"
      class="summary"
    >
      <span class="summary-title">{{ quote.carrier }} · {{ quote.service_name }}</span>
      <el-tag
        :type="quote.delivery_mode === 'pickup' ? 'warning' : 'success'"
        effect="plain"
        size="small"
      >
        {{ DELIVERY_LABELS[quote.delivery_mode] }}
      </el-tag>
      <span class="summary-price">{{ formatEur(quote.price_eur) }} €</span>
    </div>

    <el-form
      v-if="!shipment"
      label-width="90px"
      class="create-form"
    >
      <el-form-item
        label="选择订单"
        required
      >
        <el-select
          v-model="selectedOrderRef"
          filterable
          :loading="ordersLoading"
          placeholder="请选择待出单订单"
          style="width: 100%"
          @change="onOrderChange"
        >
          <el-option
            v-for="order in orders"
            :key="order.id"
            :label="`${order.order_ref} · ${order.recipient_name} · ${order.postcode}`"
            :value="order.order_ref"
          />
        </el-select>
        <div
          v-if="ordersError"
          class="field-error"
        >
          {{ ordersError }}
        </div>
        <div
          v-else-if="preselectHint"
          class="field-hint"
        >
          {{ preselectHint }}
        </div>
        <div
          v-else-if="!ordersLoading && orders.length === 0"
          class="field-hint"
        >
          没有待出单的订单
        </div>
      </el-form-item>

      <el-form-item
        v-if="isPickup"
        label="自提点"
        required
      >
        <el-select
          v-model="selectedPickupPointId"
          filterable
          :loading="pickupLoading"
          :disabled="!selectedOrderRef"
          placeholder="请选择自提点"
          style="width: 100%"
        >
          <el-option
            v-for="point in pickupPoints"
            :key="point.id"
            :label="`${point.name} · ${point.address} · ${point.postcode}`"
            :value="point.id"
          />
        </el-select>
        <div
          v-if="pickupError"
          class="field-error"
        >
          {{ pickupError }}
        </div>
        <div
          v-else-if="selectedOrderRef && !pickupLoading && pickupPoints.length === 0"
          class="field-hint"
        >
          该邮编附近没有可用自提点
        </div>
      </el-form-item>
    </el-form>

    <el-alert
      v-if="submitError"
      :title="submitError"
      type="error"
      :closable="false"
      show-icon
      class="submit-error"
    />

    <div
      v-if="shipment"
      class="result"
    >
      <el-alert
        v-if="shipment.fallback_reason"
        title="已自动改用其它渠道"
        type="warning"
        :description="shipment.fallback_reason"
        :closable="false"
        show-icon
      />

      <el-descriptions
        :column="2"
        size="small"
        border
        class="shipment-info"
      >
        <el-descriptions-item label="出单状态">
          <el-tag
            :type="statusType(shipment.status)"
            size="small"
          >
            {{ statusLabel(shipment.status) }}
          </el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="参考号">
          {{ shipment.reference }}
        </el-descriptions-item>
        <el-descriptions-item label="渠道">
          {{ shipment.carrier }} / {{ shipment.service }}
        </el-descriptions-item>
        <el-descriptions-item label="跟踪号">
          {{ shipment.tracking_number ?? '—' }}
        </el-descriptions-item>
      </el-descriptions>

      <div
        v-if="shipment.status === 'created'"
        class="created"
      >
        <p>
          出单成功，跟踪号：
          <strong>{{ shipment.tracking_number ?? '—' }}</strong>
        </p>
        <el-button
          type="primary"
          link
          @click="openLabel"
        >
          打开面单
        </el-button>
      </div>

      <div
        v-else-if="shipment.status === 'failed'"
        class="failed"
      >
        <el-alert
          title="出单失败"
          type="error"
          :description="shipment.last_error ?? '渠道返回未知错误'"
          :closable="false"
          show-icon
        />
        <div
          v-if="alternatives.length > 0"
          class="alternatives"
        >
          <p>可改用以下同派送方式的备选渠道：</p>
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
              width="100"
            >
              <template #default="{ row }">
                <el-button
                  type="primary"
                  size="small"
                  :loading="fallbackKey === optionKey(row)"
                  :disabled="fallbackKey !== '' && fallbackKey !== optionKey(row)"
                  @click="chooseFallback(row)"
                >
                  改用它
                </el-button>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </div>

      <div
        v-else
        class="processing"
      >
        <el-alert
          title="处理中"
          type="info"
          description="正在等待渠道返回结果，每 2 秒自动查询一次（最多 15 次）。"
          :closable="false"
          show-icon
        />
      </div>
    </div>

    <template #footer>
      <el-button @click="visible = false">
        关闭
      </el-button>
      <el-button
        v-if="auth.canOperate && !shipment"
        type="primary"
        :loading="submitting"
        :disabled="!canSubmit"
        @click="submit"
      >
        确认出单
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.summary {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 12px;
  margin-bottom: 16px;
  background: var(--el-fill-color-light);
  border-radius: 4px;
}
.summary-title {
  font-weight: 600;
}
.summary-price {
  margin-left: auto;
  font-weight: 600;
  color: var(--el-color-danger);
}
.field-error {
  margin-top: 4px;
  font-size: 12px;
  color: var(--el-color-danger);
}
.field-hint {
  margin-top: 4px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.submit-error {
  margin-top: 8px;
}
.result {
  margin-top: 8px;
}
.shipment-info {
  margin-top: 12px;
}
.created p {
  margin: 16px 0 8px;
}
.alternatives {
  margin-top: 12px;
}
.alternatives p {
  margin: 0 0 8px;
  color: var(--el-text-color-regular);
}
.processing {
  margin-top: 12px;
}
</style>
