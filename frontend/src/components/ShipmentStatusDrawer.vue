<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'

import { api, errorMessage } from '@/api/client'
import type { components } from '@/api/schema'
import AppIcon from '@/components/AppIcon.vue'
import CarrierBadge from '@/components/CarrierBadge.vue'
import CopyButton from '@/components/CopyButton.vue'
import TrackingDrawer from '@/components/TrackingDrawer.vue'
import { useMerchantStore } from '@/stores/merchant'
import { openLabelPdf } from '@/utils/download'
import { orderStatusLabel, orderStatusTagType } from '@/utils/labels'

type ShipmentOut = components['schemas']['ShipmentOut']
type ShipmentStatus = ShipmentOut['status']

const props = defineProps<{
  modelValue: boolean
  /** Shipment status to list; null keeps the drawer empty. */
  status: ShipmentStatus | null
}>()

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
}>()

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value),
})

const PAGE_SIZE = 20

const router = useRouter()
const merchant = useMerchantStore()

const items = ref<ShipmentOut[]>([])
const total = ref(0)
const page = ref(1)
const loading = ref(false)
const loadError = ref('')
const trackingVisible = ref(false)
const trackingShipmentId = ref<number | null>(null)

let loadRun = 0

const title = computed(() =>
  props.status === null ? '运单明细' : `运单明细 · ${orderStatusLabel(props.status)}`,
)
const isCancelled = computed(() => props.status === 'cancelled')

function formatDateTime(value: string | null | undefined): string {
  if (!value) {
    return '—'
  }
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', { hour12: false })
}

async function load(): Promise<void> {
  const run = ++loadRun
  const merchantCode = merchant.currentCode
  if (props.status === null || merchantCode === '') {
    items.value = []
    total.value = 0
    return
  }
  loading.value = true
  loadError.value = ''
  try {
    const { data, error } = await api.GET('/shipments', {
      params: {
        query: {
          merchant_code: merchantCode,
          status: props.status,
          page: page.value,
          page_size: PAGE_SIZE,
        },
      },
    })
    if (run !== loadRun) {
      return
    }
    if (error) {
      items.value = []
      total.value = 0
      loadError.value = errorMessage(error)
      return
    }
    items.value = data?.items ?? []
    total.value = data?.total ?? 0
  } catch (error) {
    if (run === loadRun) {
      loadError.value = errorMessage(error)
    }
  } finally {
    if (run === loadRun) {
      loading.value = false
    }
  }
}

function onPageChange(value: number): void {
  page.value = value
  void load()
}

/** Open the orders page filtered down to one order. */
function openOrder(orderRef: string): void {
  visible.value = false
  void router.push({ name: 'orders', query: { q: orderRef } })
}

/** Open the orders page with the matching order status, when one exists. */
function openOrdersPage(): void {
  visible.value = false
  const query: Record<string, string> = {}
  if (props.status !== null && props.status !== 'cancelled') {
    query.status = props.status
  }
  void router.push({ name: 'orders', query })
}

function openTracking(shipment: ShipmentOut): void {
  trackingShipmentId.value = shipment.id
  trackingVisible.value = true
}

watch(
  () => [props.modelValue, props.status, merchant.currentCode] as const,
  ([open]) => {
    if (open) {
      page.value = 1
      void load()
    }
  },
)
</script>

<template>
  <el-drawer
    v-model="visible"
    :title="title"
    size="min(880px, 92vw)"
    class="status-drawer"
  >
    <template #header>
      <div class="drawer-head">
        <span class="drawer-head__title">{{ title }}</span>
        <span class="muted num">共 {{ total }} 条</span>
        <button
          type="button"
          class="go-link"
          @click="openOrdersPage"
        >
          去订单页
          <AppIcon
            name="chevronRight"
            :size="14"
          />
        </button>
      </div>
    </template>

    <p
      v-if="isCancelled"
      class="note"
    >
      已作废的运单是历史记录，对应订单可能已经重新出单，所以订单页的数量可能与这里不同。
    </p>

    <el-alert
      v-if="loadError"
      :title="loadError"
      type="error"
      :closable="false"
      show-icon
      class="load-error"
    />

    <el-table
      v-loading="loading"
      :data="items"
      size="small"
    >
      <el-table-column
        label="订单号"
        min-width="120"
      >
        <template #default="{ row }">
          <button
            type="button"
            class="order-link mono"
            :title="`在订单页查看 ${row.order_ref}`"
            @click="openOrder(row.order_ref)"
          >
            {{ row.order_ref }}
          </button>
        </template>
      </el-table-column>
      <el-table-column
        label="跟踪号"
        min-width="170"
      >
        <template #default="{ row }">
          <span
            v-if="row.tracking_number"
            class="tracking"
          >
            <router-link
              :to="{ name: 'shipment-detail', params: { id: row.id } }"
              class="text-link mono"
              @click="visible = false"
            >
              {{ row.tracking_number }}
            </router-link>
            <CopyButton :text="row.tracking_number" />
          </span>
          <span
            v-else
            class="placeholder"
          >—</span>
        </template>
      </el-table-column>
      <el-table-column
        label="渠道 / 服务"
        min-width="190"
      >
        <template #default="{ row }">
          <CarrierBadge
            :carrier="row.carrier"
            :service="row.service"
          />
        </template>
      </el-table-column>
      <el-table-column
        label="状态"
        width="84"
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
        :label="isCancelled ? '作废时间' : '创建时间'"
        width="150"
      >
        <template #default="{ row }">
          <span class="num placeholder">{{
            formatDateTime(isCancelled ? row.cancelled_at : row.created_at)
          }}</span>
        </template>
      </el-table-column>
      <el-table-column
        v-if="isCancelled"
        label="作废原因"
        min-width="140"
        show-overflow-tooltip
      >
        <template #default="{ row }">
          {{ row.cancel_reason ?? '—' }}
        </template>
      </el-table-column>
      <el-table-column
        v-else
        label="操作"
        width="96"
      >
        <template #default="{ row }">
          <div class="row-actions">
            <el-button
              v-if="row.status === 'created'"
              link
              type="primary"
              @click="openLabelPdf(row.id)"
            >
              面单
            </el-button>
            <el-button
              link
              @click="openTracking(row)"
            >
              轨迹
            </el-button>
          </div>
        </template>
      </el-table-column>
      <template #empty>
        <el-empty
          description="没有该状态的运单"
          :image-size="60"
        />
      </template>
    </el-table>

    <div
      v-if="total > PAGE_SIZE"
      class="pager"
    >
      <el-pagination
        :current-page="page"
        :page-size="PAGE_SIZE"
        :total="total"
        layout="prev, pager, next"
        small
        @current-change="onPageChange"
      />
    </div>

    <TrackingDrawer
      v-model="trackingVisible"
      :shipment-id="trackingShipmentId"
    />
  </el-drawer>
</template>

<style scoped>
.drawer-head {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}
.drawer-head__title {
  color: var(--app-text-primary);
  font-size: 16px;
  font-weight: 600;
}
.go-link {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  margin-left: auto;
  padding: 4px 8px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--app-brand);
  font-size: 13px;
  cursor: pointer;
}
.go-link:hover {
  background: var(--app-brand-soft);
}
.note {
  margin: 0 0 12px;
  padding: 8px 12px;
  border-radius: 8px;
  background: var(--app-bg-elevated);
  color: var(--app-text-secondary);
  font-size: 12.5px;
  line-height: 1.5;
}
.load-error {
  margin-bottom: 12px;
}
.order-link {
  padding: 0;
  border: none;
  background: transparent;
  color: var(--app-brand);
  cursor: pointer;
}
.order-link:hover {
  text-decoration: underline;
}
.tracking {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.placeholder {
  color: var(--app-text-muted);
}
.row-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}
.row-actions .el-button + .el-button {
  margin-left: 0;
}
.pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}
</style>
