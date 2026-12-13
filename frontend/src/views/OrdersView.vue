<script setup lang="ts">
import type { TableInstance } from 'element-plus'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { api, errorMessage } from '@/api/client'
import type { components } from '@/api/schema'
import BatchShipDialog from '@/components/BatchShipDialog.vue'
import EditOrderDialog from '@/components/EditOrderDialog.vue'
import ImportOrdersButton from '@/components/ImportOrdersButton.vue'
import TrackingDrawer from '@/components/TrackingDrawer.vue'
import { useAuthStore } from '@/stores/auth'
import { useMerchantStore } from '@/stores/merchant'
import { downloadCsv, openBatchLabels, openLabelPdf } from '@/utils/download'
import {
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

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const merchant = useMerchantStore()

const status = ref<'' | OrderFilterStatus>('')
const keyword = ref('')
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

function channelText(order: OrderOut): string {
  const shipment = order.shipment
  return shipment ? `${shipment.carrier} / ${shipment.service}` : '—'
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
  <div class="orders">
    <el-card>
      <div class="filters">
        <el-select
          v-model="status"
          placeholder="出单状态"
          style="width: 150px"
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

        <el-input
          v-model="keyword"
          placeholder="订单号或收件人"
          clearable
          style="width: 260px"
          @keyup.enter="searchNow"
        />

        <div class="spacer" />

        <el-button
          plain
          @click="openExportDialog"
        >
          导出对账 CSV
        </el-button>
        <ImportOrdersButton @imported="loadOrders" />
      </div>

      <div
        v-if="selectedOrders.length > 0"
        class="selection-bar"
      >
        <span class="selected-count">已选 {{ selectedOrders.length }} 单</span>
        <el-button
          v-if="allSelectedUnshipped && auth.canOperate"
          type="primary"
          size="small"
          @click="openBatchDialog"
        >
          批量出单
        </el-button>
        <el-button
          v-if="allSelectedCreated"
          type="success"
          size="small"
          plain
          @click="mergePrint"
        >
          合并打印面单
        </el-button>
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
        border
        stripe
        class="orders-table"
        @selection-change="onSelectionChange"
      >
        <el-table-column
          type="selection"
          width="44"
        />
        <el-table-column
          prop="order_ref"
          label="订单号"
          min-width="150"
        />
        <el-table-column
          prop="recipient_name"
          label="收件人"
          min-width="120"
        />
        <el-table-column
          label="邮编 / 城市"
          min-width="130"
        >
          <template #default="{ row }">
            {{ row.postcode }} {{ row.city }}
          </template>
        </el-table-column>
        <el-table-column
          prop="weight_kg"
          label="重量 kg"
          width="100"
          align="right"
        />
        <el-table-column
          label="出单状态"
          width="110"
        >
          <template #default="{ row }">
            <router-link
              v-if="row.shipment"
              :to="{ name: 'shipment-detail', params: { id: row.shipment.id } }"
              class="detail-link"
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
          min-width="160"
        >
          <template #default="{ row }">
            {{ channelText(row) }}
          </template>
        </el-table-column>
        <el-table-column
          label="跟踪号"
          min-width="150"
        >
          <template #default="{ row }">
            <router-link
              v-if="row.shipment?.tracking_number"
              :to="{ name: 'shipment-detail', params: { id: row.shipment.id } }"
              class="detail-link"
            >
              {{ trackingText(row) }}
            </router-link>
            <span v-else>—</span>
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
          label="操作"
          width="210"
          fixed="right"
        >
          <template #default="{ row }">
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
                  type="primary"
                  @click="openEdit(row)"
                >
                  编辑
                </el-button>
              </template>
              <span v-else>—</span>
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
                type="primary"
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
                type="primary"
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
            <span v-else>—</span>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="暂无订单" />
        </template>
      </el-table>

      <div class="pagination">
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
    </el-card>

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
.filters {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.spacer {
  flex: 1;
}
.selection-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 12px;
  padding: 8px 12px;
  background: var(--el-fill-color-light);
  border-radius: 4px;
}
.selected-count {
  color: var(--el-text-color-regular);
  font-size: 13px;
}
.muted {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.load-error {
  margin-top: 12px;
}
.orders-table {
  margin-top: 16px;
}
.detail-link {
  color: var(--el-color-primary);
  text-decoration: none;
}
.detail-link:hover {
  text-decoration: underline;
}
.pagination {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}
</style>
