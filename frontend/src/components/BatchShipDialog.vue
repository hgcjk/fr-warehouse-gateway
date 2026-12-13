<script setup lang="ts">
import { ElMessage } from 'element-plus'
import { computed, ref, watch } from 'vue'

import { api, errorMessage } from '@/api/client'
import type { components } from '@/api/schema'
import { useMerchantStore } from '@/stores/merchant'
import { openBatchLabels } from '@/utils/download'
import { carrierLabel, type TagType } from '@/utils/labels'

type BatchShipmentItem = components['schemas']['BatchShipmentItem']
type BatchShipmentRequest = components['schemas']['BatchShipmentRequest']
type BatchShipmentResult = components['schemas']['BatchShipmentResult']
type BatchSummary = components['schemas']['BatchSummary']
type OrderOut = components['schemas']['OrderOut']
type TariffOut = components['schemas']['TariffOut']

const props = defineProps<{
  modelValue: boolean
  orders: OrderOut[]
}>()

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  completed: []
}>()

const OUTCOME_LABELS: Record<BatchShipmentItem['outcome'], string> = {
  created: '已出单',
  existing: '已存在',
  pending: '处理中',
  needs_confirmation: '待确认',
  failed: '失败',
  error: '错误',
}

const OUTCOME_TAG_TYPES: Record<BatchShipmentItem['outcome'], TagType> = {
  created: 'success',
  existing: 'info',
  pending: 'warning',
  needs_confirmation: 'warning',
  failed: 'danger',
  error: 'danger',
}

const SUMMARY_FIELDS: { key: keyof BatchSummary; label: string }[] = [
  { key: 'created', label: '新出单' },
  { key: 'existing', label: '已存在' },
  { key: 'pending', label: '处理中' },
  { key: 'needs_confirmation', label: '待确认' },
  { key: 'failed', label: '失败' },
  { key: 'error', label: '错误' },
]

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value),
})

const merchant = useMerchantStore()

const mode = ref<'cheapest' | 'fixed'>('cheapest')
const tariffs = ref<TariffOut[]>([])
const tariffsLoading = ref(false)
const tariffsError = ref('')
const carrier = ref('')
const service = ref('')
const submitting = ref(false)
const submitError = ref('')
const result = ref<BatchShipmentResult | null>(null)

const homeTariffs = computed(() =>
  tariffs.value.filter((tariff) => tariff.delivery_mode === 'home'),
)
const carrierOptions = computed(() =>
  Array.from(new Set(homeTariffs.value.map((tariff) => tariff.carrier))).sort(),
)
const serviceOptions = computed(() =>
  homeTariffs.value.filter((tariff) => tariff.carrier === carrier.value),
)
const canSubmit = computed(() => {
  if (submitting.value || result.value !== null || props.orders.length === 0) {
    return false
  }
  if (merchant.currentCode === '') {
    return false
  }
  if (mode.value === 'fixed') {
    return carrier.value !== '' && service.value !== ''
  }
  return true
})
const summaryRows = computed(() => {
  const summary = result.value?.summary
  if (!summary) {
    return []
  }
  return SUMMARY_FIELDS.map((field) => ({
    label: field.label,
    value: summary[field.key],
  }))
})
const printableIds = computed(() => {
  const items = result.value?.items ?? []
  return items
    .filter(
      (item) =>
        typeof item.shipment_id === 'number' &&
        (item.outcome === 'created' || item.outcome === 'existing'),
    )
    .map((item) => item.shipment_id as number)
})

function formatEur(value: string | null | undefined): string {
  if (!value) {
    return '—'
  }
  const [whole = '0', fraction = ''] = value.split('.')
  return `${whole}.${(fraction + '00').slice(0, 2)}`
}

function reset(): void {
  mode.value = 'cheapest'
  carrier.value = ''
  service.value = ''
  tariffsError.value = ''
  submitError.value = ''
  submitting.value = false
  result.value = null
}

async function loadTariffs(): Promise<void> {
  tariffsLoading.value = true
  tariffsError.value = ''
  try {
    const { data, error } = await api.GET('/tariffs')
    if (error) {
      tariffsError.value = errorMessage(error)
      return
    }
    tariffs.value = data ?? []
  } catch (error) {
    tariffsError.value = errorMessage(error)
  } finally {
    tariffsLoading.value = false
  }
}

function onCarrierChange(): void {
  service.value = ''
}

async function submit(): Promise<void> {
  if (!canSubmit.value) {
    return
  }
  submitting.value = true
  submitError.value = ''
  try {
    const body: BatchShipmentRequest = {
      merchant_code: merchant.currentCode,
      order_refs: props.orders.map((order) => order.order_ref),
      mode: mode.value,
      delivery_mode: 'home',
    }
    if (mode.value === 'fixed') {
      body.carrier = carrier.value
      body.service = service.value
    }
    const { data, error } = await api.POST('/shipments/batch', { body })
    if (error) {
      submitError.value = errorMessage(error)
      return
    }
    if (!data) {
      return
    }
    result.value = data
    ElMessage.success('批量出单已完成')
    emit('completed')
  } catch (error) {
    submitError.value = errorMessage(error)
  } finally {
    submitting.value = false
  }
}

function printLabels(): void {
  if (printableIds.value.length > 0) {
    void openBatchLabels(printableIds.value)
  }
}

watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      reset()
      void loadTariffs()
    }
  },
)
</script>

<template>
  <el-dialog
    v-model="visible"
    :title="`批量出单（${orders.length} 单）`"
    width="760px"
    :close-on-click-modal="false"
  >
    <template v-if="result === null">
      <el-form label-width="120px">
        <el-form-item label="出单模式">
          <el-radio-group v-model="mode">
            <el-radio value="cheapest">
              各自最低价
            </el-radio>
            <el-radio value="fixed">
              统一指定渠道+服务
            </el-radio>
          </el-radio-group>
        </el-form-item>

        <template v-if="mode === 'fixed'">
          <el-form-item
            label="渠道"
            required
          >
            <el-select
              v-model="carrier"
              filterable
              placeholder="请选择渠道"
              style="width: 100%"
              @change="onCarrierChange"
            >
              <el-option
                v-for="item in carrierOptions"
                :key="item"
                :label="`${carrierLabel(item)}（${item}）`"
                :value="item"
              />
            </el-select>
          </el-form-item>
          <el-form-item
            label="服务"
            required
          >
            <el-select
              v-model="service"
              filterable
              :disabled="carrier === ''"
              :loading="tariffsLoading"
              placeholder="请选择服务"
              style="width: 100%"
            >
              <el-option
                v-for="item in serviceOptions"
                :key="item.service"
                :label="`${item.name}（${item.service}）`"
                :value="item.service"
              />
            </el-select>
          </el-form-item>
        </template>

        <el-form-item label="派送方式">
          <span>仅送货上门</span>
        </el-form-item>
      </el-form>

      <el-alert
        v-if="tariffsError"
        :title="tariffsError"
        type="error"
        :closable="false"
        show-icon
      />
      <el-alert
        v-if="submitError"
        :title="submitError"
        type="error"
        :closable="false"
        show-icon
        class="submit-error"
      />
    </template>

    <template v-else>
      <el-descriptions
        :column="6"
        size="small"
        border
        class="summary"
      >
        <el-descriptions-item
          v-for="item in summaryRows"
          :key="item.label"
          :label="item.label"
        >
          {{ item.value }}
        </el-descriptions-item>
      </el-descriptions>

      <el-table
        :data="result.items"
        size="small"
        border
        class="result-table"
      >
        <el-table-column
          prop="order_ref"
          label="订单号"
          min-width="150"
        />
        <el-table-column
          label="结果"
          width="100"
        >
          <template #default="{ row }">
            <el-tag
              :type="OUTCOME_TAG_TYPES[row.outcome as BatchShipmentItem['outcome']]"
              size="small"
            >
              {{ OUTCOME_LABELS[row.outcome as BatchShipmentItem['outcome']] ?? row.outcome }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column
          label="渠道 / 服务"
          min-width="150"
        >
          <template #default="{ row }">
            {{ row.carrier && row.service ? `${row.carrier} / ${row.service}` : '—' }}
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
          prop="message"
          label="说明"
          min-width="160"
          show-overflow-tooltip
        />
      </el-table>
    </template>

    <template #footer>
      <el-button @click="visible = false">
        关闭
      </el-button>
      <el-button
        v-if="result === null"
        type="primary"
        :loading="submitting"
        :disabled="!canSubmit"
        @click="submit"
      >
        确认批量出单
      </el-button>
      <el-button
        v-else
        type="primary"
        :disabled="printableIds.length === 0"
        @click="printLabels"
      >
        打印本批面单
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.submit-error {
  margin-top: 12px;
}
.summary {
  margin-bottom: 16px;
}
.result-table {
  margin-top: 4px;
}
</style>
