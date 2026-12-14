<script setup lang="ts">
import type { TableInstance } from 'element-plus'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { api, errorMessage } from '@/api/client'
import type { components } from '@/api/schema'
import AppIcon from '@/components/AppIcon.vue'
import BatchShipDialog from '@/components/BatchShipDialog.vue'
import CarrierBadge from '@/components/CarrierBadge.vue'
import CopyButton from '@/components/CopyButton.vue'
import EditOrderDialog from '@/components/EditOrderDialog.vue'
import ImportOrdersButton from '@/components/ImportOrdersButton.vue'
import TrackingDrawer from '@/components/TrackingDrawer.vue'
import { useAuthStore } from '@/stores/auth'
import { useMerchantStore } from '@/stores/merchant'
import { downloadCsv, openBatchLabels, openLabelPdf } from '@/utils/download'
import {
  CARRIER_LABELS,
  ORDER_STATUS_LABELS,
  orderStatusLabel,
  orderStatusTagType,
  type OrderStatus,
} from '@/utils/labels'

type OrderOut = components['schemas']['OrderOut']
type OrderFilterStatus = Exclude<OrderStatus, 'cancelled'>
type ExportStatus = 'pending' | 'creating' | 'created' | 'failed' | 'unknown'

const ORDER_STATUS_VALUES: OrderFilterStatus[] = [
  'none',
  'pending',
  'creating',
  'created',
  'failed',
  'unknown',
]
const EXPORT_STATUS_VALUES: ExportStatus[] = [
  'pending',
  'creating',
  'created',
  'failed',
  'unknown',
]
const PAGE_SIZES = [10, 20, 50]
const CARRIER_VALUES = Object.keys(CARRIER_LABELS)

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const merchant = useMerchantStore()

const status = ref<'' | OrderFilterStatus>('')
const keyword = ref('')
const carrier = ref('')
const page = ref(1)
const pageSize = ref(20)

const orders = ref<OrderOut[]>([])
const total = ref(0)
const loading = ref(false)
const loadError = ref('')

const trackingVisible = ref(false)
const trackingShipmentId = ref<number | null>(null)

const tableRef = ref<TableInstance>()
const selectedOrders = ref<OrderOut[]>([])
const editVisible = ref(false)
const editOrder = ref<OrderOut | null>(null)
const batchVisible = ref(false)
const batchOrders = ref<OrderOut[]>([])
const exportVisible = ref(false)
const exportStatus = ref<'' | ExportStatus>('')
const exportRange = ref<[string, string] | null>(null)
const exporting = ref(false)

const allSelectedUnshipped = computed(
  () =>
    selectedOrders.value.length > 0 &&
    selectedOrders.value.every((order) => order.shipment === null),
)
const allSelectedCreated = computed(
  () =>
    selectedOrders.value.length > 0 &&
    selectedOrders.value.every((order) => order.shipment?.status === 'created'),
)

let loadRun = 0
let keywordTimer: ReturnType<typeof setTimeout> | null = null

function queryText(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

function parseStatus(value: unknown): '' | OrderFilterStatus {
  const text = queryText(value)
  return ORDER_STATUS_VALUES.includes(text as OrderFilterStatus)
    ? (text as OrderFilterStatus)
    : ''
}

function parseCarrier(value: unknown): string {
  const text = queryText(value)
  return CARRIER_VALUES.includes(text) ? text : ''
}

function parsePage(value: unknown): number {
  const parsed = Number(queryText(value))
  return Number.isInteger(parsed) && parsed >= 1 ? parsed : 1
}

function parsePageSize(value: unknown): number {
  const parsed = Number(queryText(value))
  return PAGE_SIZES.includes(parsed) ? parsed : 20
}

function normalizedRouteQuery(): Record<string, string> {
  const result: Record<string, string> = {}
  for (const [key, value] of Object.entries(route.query)) {
    if (typeof value === 'string' && value !== '') {
      result[key] = value
    }
  }
  return result
}

function sameQuery(left: Record<string, string>, right: Record<string, string>): boolean {
  const leftKeys = Object.keys(left)
  if (leftKeys.length !== Object.keys(right).length) {
    return false
  }
  return leftKeys.every((key) => left[key] === right[key])
}

function writeQuery(): void {
  const next: Record<string, string> = {}
  if (status.value !== '') {
    next.status = status.value
  }
  if (carrier.value !== '') {
    next.carrier = carrier.value
  }
  const q = keyword.value.trim()
  if (q !== '') {
    next.q = q
  }
  next.page = String(page.value)
  next.page_size = String(pageSize.value)
  if (sameQuery(next, normalizedRouteQuery())) {
    return
  }
  void router.replace({ query: next })
}

function applyRouteQuery(): void {
  status.value = parseStatus(route.query.status)
  carrier.value = parseCarrier(route.query.carrier)
  keyword.value = queryText(route.query.q)
  page.value = parsePage(route.query.page)
  pageSize.value = parsePageSize(route.query.page_size)
  void loadOrders()
}

async function loadOrders(): Promise<void> {
  const run = ++loadRun
  const merchantCode = merchant.currentCode
  if (merchantCode === '') {
    orders.value = []
    total.value = 0
    loading.value = false
    loadError.value = '暂无可用商户，请刷新页面重试'
    return
  }
  loading.value = true
  loadError.value = ''
  try {
    const q = keyword.value.trim()
    const { data, error } = await api.GET('/orders', {
      params: {
        query: {
          merchant_code: merchantCode,
          status: status.value === '' ? null : status.value,
          carrier: carrier.value === '' ? null : carrier.value,
          q: q === '' ? null : q,
          page: page.value,
          page_size: pageSize.value,
        },
      },
    })
    if (run !== loadRun) {
      return
    }
    if (error) {
      orders.value = []
      total.value = 0
      loadError.value = errorMessage(error)
      return
    }
    orders.value = data?.items ?? []
    total.value = data?.total ?? 0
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

const hasFilters = computed(
  () => status.value !== '' || carrier.value !== '' || keyword.value.trim() !== '',
)

function clearFilters(): void {
  status.value = ''
  carrier.value = ''
  keyword.value = ''
  page.value = 1
  writeQuery()
}

function onStatusChange(): void {
  page.value = 1
  writeQuery()
}

function scheduleKeywordSearch(): void {
  if (keywordTimer !== null) {
    clearTimeout(keywordTimer)
  }
  keywordTimer = setTimeout(() => {
    keywordTimer = null
    page.value = 1
    writeQuery()
  }, 300)
}

function searchNow(): void {
  if (keywordTimer !== null) {
    clearTimeout(keywordTimer)
    keywordTimer = null
  }
  page.value = 1
  writeQuery()
}

function onPageChange(value: number): void {
  page.value = value
  writeQuery()
}

function onPageSizeChange(value: number): void {
  pageSize.value = value
  page.value = 1
  writeQuery()
}

function formatDateTime(value: string | null | undefined): string {
  if (!value) {
    return '—'
  }
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', { hour12: false })
}

function orderStatus(order: OrderOut): OrderStatus {
  return order.shipment?.status ?? 'none'
}

function trackingText(order: OrderOut): string {
  return order.shipment?.tracking_number ?? '—'
}

function isCreated(order: OrderOut): boolean {
  return order.shipment?.status === 'created'
}

function startShipment(order: OrderOut): void {
  const query: Record<string, string> = {
    order_ref: order.order_ref,
    weight_kg: order.weight_kg,
    postcode: order.postcode,
  }
  if (order.length_cm !== null) {
    query.length_cm = order.length_cm
  }
  if (order.width_cm !== null) {
    query.width_cm = order.width_cm
  }
  if (order.height_cm !== null) {
    query.height_cm = order.height_cm
  }
  void router.push({ name: 'quotes', query })
}

function openLabel(order: OrderOut): void {
  const shipment = order.shipment
  if (!shipment) {
    return
  }
  void openLabelPdf(shipment.id)
}

function openTracking(order: OrderOut): void {
  const shipment = order.shipment
  if (!shipment) {
    return
  }
  trackingShipmentId.value = shipment.id
  trackingVisible.value = true
}

function openShipment(order: OrderOut): void {
  const shipment = order.shipment
  if (!shipment) {
    return
  }
  void router.push({ name: 'shipment-detail', params: { id: shipment.id } })
}

function onSelectionChange(rows: OrderOut[]): void {
  selectedOrders.value = rows
}

function openEdit(order: OrderOut): void {
  if (!auth.canOperate) {
    return
  }
  editOrder.value = order
  editVisible.value = true
}

function onOrderSaved(): void {
  void loadOrders()
}

function openBatchDialog(): void {
  if (!auth.canOperate) {
    return
  }
  batchOrders.value = selectedOrders.value.filter((order) => order.shipment === null)
  if (batchOrders.value.length === 0) {
    return
  }
  batchVisible.value = true
}

function onBatchCompleted(): void {
  void loadOrders()
}

function mergePrint(): void {
  const ids = selectedOrders.value
    .map((order) => order.shipment?.id)
    .filter((id): id is number => typeof id === 'number')
  if (ids.length > 0) {
    void openBatchLabels(ids)
  }
}

function openExportDialog(): void {
  exportVisible.value = true
}

function fileStamp(): string {
  const now = new Date()
  const month = String(now.getMonth() + 1).padStart(2, '0')
  const day = String(now.getDate()).padStart(2, '0')
  return `${now.getFullYear()}${month}${day}`
}

async function confirmExport(): Promise<void> {
  if (merchant.currentCode === '') {
    return
  }
  const params = new URLSearchParams({ merchant_code: merchant.currentCode })
  if (exportStatus.value !== '') {
    params.set('status', exportStatus.value)
  }
  if (exportRange.value !== null) {
    params.set('date_from', exportRange.value[0])
    params.set('date_to', exportRange.value[1])
  }
  exporting.value = true
  try {
    await downloadCsv(
      `/api/shipments/export.csv?${params.toString()}`,
      `shipments-${fileStamp()}.csv`,
    )
    exportVisible.value = false
  } finally {
    exporting.value = false
  }
}

function onMerchantChange(): void {
  page.value = 1
  if (queryText(route.query.page) === '1' || queryText(route.query.page) === '') {
    void loadOrders()
    return
  }
  writeQuery()
}

watch(() => merchant.currentCode, () => onMerchantChange())

watch(batchVisible, (open) => {
  if (!open) {
    tableRef.value?.clearSelection()
  }
})

watch(
  () => route.query,
  () => applyRouteQuery(),
  { immediate: true, deep: true },
)

watch(keyword, () => {
  if (keyword.value.trim() === queryText(route.query.q)) {
    return
  }
  scheduleKeywordSearch()
})

onBeforeUnmount(() => {
  if (keywordTimer !== null) {
    clearTimeout(keywordTimer)
  }
})
</script>

<template>
  <div class="page orders">
    <div class="panel">
      <div class="toolbar">
        <el-select
          v-model="status"
          placeholder="出单状态"
          style="width: 120px"
          @change="onStatusChange"
        >
          <el-option
            label="全部"
            value=""
          />
          <el-option
            v-for="item in ORDER_STATUS_VALUES"
            :key="item"
            :label="ORDER_STATUS_LABELS[item]"
            :value="item"
          />
        </el-select>

        <el-select
          v-model="carrier"
          placeholder="全部渠道"
          clearable
          style="width: 150px"
          @change="onStatusChange"
        >
          <el-option
            v-for="item in CARRIER_VALUES"
            :key="item"
            :label="CARRIER_LABELS[item]"
            :value="item"
          />
        </el-select>

        <el-input
          v-model="keyword"
          placeholder="订单号或收件人，回车搜索"
          clearable
          style="width: 220px"
          @keyup.enter="searchNow"
        >
          <template #prefix>
            <AppIcon
              name="search"
              :size="15"
            />
          </template>
        </el-input>

        <el-button
          v-if="hasFilters"
          text
          @click="clearFilters"
        >
          <AppIcon
            name="close"
            :size="14"
          />
          <span class="btn-text">清除筛选</span>
        </el-button>

        <div class="toolbar__spacer" />

        <el-button @click="openExportDialog">
          <AppIcon
            name="download"
            :size="15"
          />
          <span class="btn-text">导出对账 CSV</span>
        </el-button>
        <ImportOrdersButton @imported="loadOrders" />
      </div>

      <el-alert
        v-if="loadError"
        :title="loadError"
        type="error"
        :closable="false"
        show-icon
        class="load-error"
      />

      <el-table
        ref="tableRef"
        v-loading="loading"
        :data="orders"
        class="orders-table"
        @selection-change="onSelectionChange"
      >
        <el-table-column
          type="selection"
          width="44"
        />
        <el-table-column
          label="订单号"
          min-width="140"
        >
          <template #default="{ row }">
            <span class="mono">{{ row.order_ref }}</span>
          </template>
        </el-table-column>
        <el-table-column
          prop="recipient_name"
          label="收件人"
          min-width="120"
        />
        <el-table-column
          label="邮编 / 城市"
          min-width="140"
        >
          <template #default="{ row }">
            <span class="num">{{ row.postcode }}</span> {{ row.city }}
          </template>
        </el-table-column>
        <el-table-column
          label="重量 kg"
          width="90"
          align="right"
        >
          <template #default="{ row }">
            <span class="num">{{ row.weight_kg }}</span>
          </template>
        </el-table-column>
        <el-table-column
          label="出单状态"
          width="104"
        >
          <template #default="{ row }">
            <router-link
              v-if="row.shipment"
              :to="{ name: 'shipment-detail', params: { id: row.shipment.id } }"
              class="tag-link"
            >
              <el-tag
                :type="orderStatusTagType(orderStatus(row))"
                size="small"
              >
                {{ orderStatusLabel(orderStatus(row)) }}
              </el-tag>
            </router-link>
            <el-tag
              v-else
              :type="orderStatusTagType(orderStatus(row))"
              size="small"
            >
              {{ orderStatusLabel(orderStatus(row)) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column
          label="渠道 / 服务"
          min-width="200"
        >
          <template #default="{ row }">
            <CarrierBadge
              v-if="row.shipment"
              :carrier="row.shipment.carrier"
              :service="row.shipment.service"
            />
            <span
              v-else
              class="placeholder"
            >—</span>
          </template>
        </el-table-column>
        <el-table-column
          label="跟踪号"
          min-width="190"
        >
          <template #default="{ row }">
            <span
              v-if="row.shipment?.tracking_number"
              class="tracking"
            >
              <router-link
                :to="{ name: 'shipment-detail', params: { id: row.shipment.id } }"
                class="text-link mono"
              >
                {{ trackingText(row) }}
              </router-link>
              <CopyButton :text="row.shipment.tracking_number" />
            </span>
            <span
              v-else
              class="placeholder"
            >—</span>
          </template>
        </el-table-column>
        <el-table-column
          label="创建时间"
          width="164"
        >
          <template #default="{ row }">
            <span class="num placeholder">{{ formatDateTime(row.created_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column
          label="操作"
          width="180"
          fixed="right"
        >
          <template #default="{ row }">
            <div class="row-actions">
              <template v-if="!row.shipment">
                <template v-if="auth.canOperate">
                  <el-button
                    link
                    type="primary"
                    @click="startShipment(row)"
                  >
                    比价出单
                  </el-button>
                  <el-button
                    link
                    @click="openEdit(row)"
                  >
                    编辑
                  </el-button>
                </template>
                <span
                  v-else
                  class="placeholder"
                >—</span>
              </template>
              <template v-else-if="isCreated(row)">
                <el-button
                  link
                  type="primary"
                  @click="openLabel(row)"
                >
                  面单
                </el-button>
                <el-button
                  link
                  @click="openTracking(row)"
                >
                  轨迹
                </el-button>
              </template>
              <template v-else-if="orderStatus(row) === 'failed'">
                <el-button
                  link
                  type="danger"
                  @click="openShipment(row)"
                >
                  处理
                </el-button>
                <el-button
                  v-if="auth.canOperate"
                  link
                  @click="openEdit(row)"
                >
                  编辑
                </el-button>
              </template>
              <template v-else-if="orderStatus(row) === 'unknown'">
                <el-button
                  link
                  type="warning"
                  @click="openShipment(row)"
                >
                  核实
                </el-button>
              </template>
              <span
                v-else
                class="placeholder"
              >—</span>
            </div>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="暂无订单" />
        </template>
      </el-table>

      <div class="pagination-bar">
        <el-pagination
          :current-page="page"
          :page-size="pageSize"
          :page-sizes="PAGE_SIZES"
          :total="total"
          layout="total, sizes, prev, pager, next, jumper"
          @current-change="onPageChange"
          @size-change="onPageSizeChange"
        />
      </div>
    </div>

    <transition name="bulk">
      <div
        v-if="selectedOrders.length > 0"
        class="bulk-bar"
        role="toolbar"
        aria-label="批量操作"
      >
        <span class="bulk-bar__count">已选 <b class="num">{{ selectedOrders.length }}</b> 单</span>
        <span
          v-if="!allSelectedUnshipped && !allSelectedCreated"
          class="bulk-bar__hint"
        >批量出单需全部为未出单，合并打印需全部为已出单</span>
        <el-button
          v-if="allSelectedUnshipped && auth.canOperate"
          type="primary"
          @click="openBatchDialog"
        >
          批量出单
        </el-button>
        <el-button
          v-if="allSelectedCreated"
          type="primary"
          @click="mergePrint"
        >
          <AppIcon
            name="printer"
            :size="15"
          />
          <span class="btn-text">合并打印面单</span>
        </el-button>
        <el-button
          text
          @click="tableRef?.clearSelection()"
        >
          取消选择
        </el-button>
      </div>
    </transition>

    <TrackingDrawer
      v-model="trackingVisible"
      :shipment-id="trackingShipmentId"
    />

    <EditOrderDialog
      v-model="editVisible"
      :order="editOrder"
      @saved="onOrderSaved"
    />

    <BatchShipDialog
      v-model="batchVisible"
      :orders="batchOrders"
      @completed="onBatchCompleted"
    />

    <el-dialog
      v-model="exportVisible"
      title="导出对账 CSV"
      width="480px"
    >
      <el-form label-width="90px">
        <el-form-item label="运单状态">
          <el-select
            v-model="exportStatus"
            style="width: 100%"
          >
            <el-option
              label="全部状态"
              value=""
            />
            <el-option
              v-for="item in EXPORT_STATUS_VALUES"
              :key="item"
              :label="ORDER_STATUS_LABELS[item]"
              :value="item"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="日期范围">
          <el-date-picker
            v-model="exportRange"
            type="daterange"
            value-format="YYYY-MM-DD"
            start-placeholder="开始日期"
            end-placeholder="结束日期"
            range-separator="至"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="说明">
          <span class="muted">日期按欧洲巴黎时间计算，留空表示不限。</span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="exportVisible = false">
          取消
        </el-button>
        <el-button
          type="primary"
          :loading="exporting"
          @click="confirmExport"
        >
          导出
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>


<style scoped>
.orders {
  padding-bottom: 72px;
}
.load-error {
  margin: 0 16px 12px;
  width: auto;
}
.orders-table {
  border-top: 1px solid var(--app-border);
}
.btn-text {
  margin-left: 6px;
}
.tracking {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.placeholder {
  color: var(--app-text-muted);
}
.tag-link {
  text-decoration: none;
}
/* Two fixed slots so the primary and secondary actions line up in every row. */
.row-actions {
  display: grid;
  grid-template-columns: 72px auto;
  align-items: center;
  column-gap: 20px;
  padding-left: 4px;
}
.row-actions .el-button {
  justify-content: flex-start;
}
.row-actions .el-button + .el-button {
  margin-left: 0;
}
.muted {
  color: var(--app-text-secondary);
  font-size: 12px;
}

/* Floating bulk-action bar shown while rows are selected. */
.bulk-bar {
  position: fixed;
  left: 50%;
  bottom: 24px;
  z-index: 20;
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 8px 10px 8px 20px;
  transform: translateX(-50%);
  border: 1px solid var(--app-border-strong);
  border-radius: 999px;
  background: var(--app-bg-elevated);
  box-shadow: 0 12px 32px rgb(16 24 40 / 18%);
  white-space: nowrap;
}
.bulk-bar__count {
  color: var(--app-text-secondary);
  font-size: 13px;
}
.bulk-bar__count b {
  color: var(--app-text-primary);
}
.bulk-bar__hint {
  color: var(--app-text-muted);
  font-size: 12px;
}
.bulk-bar .el-button + .el-button {
  margin-left: 0;
}
.bulk-enter-active,
.bulk-leave-active {
  transition:
    opacity 0.18s,
    transform 0.18s;
}
.bulk-enter-from,
.bulk-leave-to {
  opacity: 0;
  transform: translate(-50%, 12px);
}
</style>
