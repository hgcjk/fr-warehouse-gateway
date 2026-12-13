<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { api, errorMessage } from '@/api/client'
import type { components } from '@/api/schema'
import ImportOrdersButton from '@/components/ImportOrdersButton.vue'
import TrackingDrawer from '@/components/TrackingDrawer.vue'
import { MERCHANT_CODE } from '@/config'
import { useAuthStore } from '@/stores/auth'
import { openLabelPdf } from '@/utils/download'
import {
  ORDER_STATUS_LABELS,
  orderStatusLabel,
  orderStatusTagType,
  type OrderStatus,
} from '@/utils/labels'

type OrderOut = components['schemas']['OrderOut']

const ORDER_STATUS_VALUES: OrderStatus[] = [
  'none',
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

const status = ref<'' | OrderStatus>('')
const keyword = ref('')
const page = ref(1)
const pageSize = ref(20)

const orders = ref<OrderOut[]>([])
const total = ref(0)
const loading = ref(false)
const loadError = ref('')

const trackingVisible = ref(false)
const trackingShipmentId = ref<number | null>(null)

let loadRun = 0
let keywordTimer: ReturnType<typeof setTimeout> | null = null

function queryText(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

function parseStatus(value: unknown): '' | OrderStatus {
  const text = queryText(value)
  return ORDER_STATUS_VALUES.includes(text as OrderStatus) ? (text as OrderStatus) : ''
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
  loading.value = true
  loadError.value = ''
  try {
    const q = keyword.value.trim()
    const { data, error } = await api.GET('/orders', {
      params: {
        query: {
          merchant_code: MERCHANT_CODE,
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
        v-loading="loading"
        :data="orders"
        border
        stripe
        class="orders-table"
      >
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
          width="180"
          fixed="right"
        >
          <template #default="{ row }">
            <template v-if="!row.shipment">
              <el-button
                v-if="auth.canOperate"
                link
                type="primary"
                @click="startShipment(row)"
              >
                比价出单
              </el-button>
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
