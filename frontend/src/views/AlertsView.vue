<script setup lang="ts">
import { ElMessage } from 'element-plus'
import { ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { api, errorMessage } from '@/api/client'
import CarrierBadge from '@/components/CarrierBadge.vue'
import CopyButton from '@/components/CopyButton.vue'
import type { components } from '@/api/schema'
import { useAuthStore } from '@/stores/auth'
import { useMerchantStore } from '@/stores/merchant'
import {
  ALERT_TYPE_LABELS,
  alertTypeLabel,
  alertTypeTagType,
  type AlertType,
} from '@/utils/labels'

type AlertOut = components['schemas']['AlertOut']
type AlertStateFilter = 'open' | 'resolved' | 'all'

const ALERT_TYPE_VALUES: AlertType[] = ['stale', 'delivery_failed', 'returned']
const STATE_VALUES: AlertStateFilter[] = ['open', 'resolved', 'all']
const PAGE_SIZES = [10, 20, 50]

const route = useRoute()
const router = useRouter()
const merchant = useMerchantStore()
const auth = useAuthStore()

const state = ref<AlertStateFilter>('open')
const alertType = ref<'' | AlertType>('')
const page = ref(1)
const pageSize = ref(20)

const alerts = ref<AlertOut[]>([])
const total = ref(0)
const loading = ref(false)
const loadError = ref('')
const resolvingId = ref<number | null>(null)

let loadRun = 0

function queryText(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

function parseState(value: unknown): AlertStateFilter {
  const text = queryText(value)
  return STATE_VALUES.includes(text as AlertStateFilter)
    ? (text as AlertStateFilter)
    : 'open'
}

function parseAlertType(value: unknown): '' | AlertType {
  const text = queryText(value)
  return ALERT_TYPE_VALUES.includes(text as AlertType) ? (text as AlertType) : ''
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
  const next: Record<string, string> = {
    state: state.value,
    page: String(page.value),
    page_size: String(pageSize.value),
  }
  if (alertType.value !== '') {
    next.alert_type = alertType.value
  }
  if (sameQuery(next, normalizedRouteQuery())) {
    return
  }
  void router.replace({ query: next })
}

function applyRouteQuery(): void {
  state.value = parseState(route.query.state)
  alertType.value = parseAlertType(route.query.alert_type)
  page.value = parsePage(route.query.page)
  pageSize.value = parsePageSize(route.query.page_size)
  void loadAlerts()
}

async function loadAlerts(): Promise<void> {
  const run = ++loadRun
  loading.value = true
  loadError.value = ''
  try {
    const { data, error } = await api.GET('/alerts', {
      params: {
        query: {
          merchant_code: merchant.currentCode === '' ? null : merchant.currentCode,
          state: state.value === 'all' ? null : state.value,
          alert_type: alertType.value === '' ? null : alertType.value,
          page: page.value,
          page_size: pageSize.value,
        },
      },
    })
    if (run !== loadRun) {
      return
    }
    if (error) {
      alerts.value = []
      total.value = 0
      loadError.value = errorMessage(error)
      return
    }
    alerts.value = data?.items ?? []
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

function onFilterChange(): void {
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

async function resolveAlert(alert: AlertOut): Promise<void> {
  if (resolvingId.value !== null) {
    return
  }
  resolvingId.value = alert.id
  loadError.value = ''
  try {
    const { error } = await api.POST('/alerts/{alert_id}/resolve', {
      params: { path: { alert_id: alert.id } },
    })
    if (error) {
      loadError.value = errorMessage(error)
      return
    }
    ElMessage.success('已标记解决')
    await loadAlerts()
  } catch (error) {
    loadError.value = errorMessage(error)
  } finally {
    resolvingId.value = null
  }
}

function formatDateTime(value: string | null | undefined): string {
  if (!value) {
    return '—'
  }
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', { hour12: false })
}

watch(
  () => route.query,
  () => applyRouteQuery(),
  { immediate: true, deep: true },
)

// Switching merchant reloads the board for that merchant.
watch(
  () => merchant.currentCode,
  () => void loadAlerts(),
)
</script>

<template>
  <div class="page alerts">
    <div class="panel">
      <div class="toolbar">
        <el-select
          v-model="state"
          placeholder="状态"
          style="width: 130px"
          @change="onFilterChange"
        >
          <el-option
            label="未解决"
            value="open"
          />
          <el-option
            label="已解决"
            value="resolved"
          />
          <el-option
            label="全部"
            value="all"
          />
        </el-select>

        <el-select
          v-model="alertType"
          placeholder="全部类型"
          style="width: 170px"
          @change="onFilterChange"
        >
          <el-option
            label="全部类型"
            value=""
          />
          <el-option
            v-for="item in ALERT_TYPE_VALUES"
            :key="item"
            :label="ALERT_TYPE_LABELS[item]"
            :value="item"
          />
        </el-select>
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
        :data="alerts"
        class="alerts-table"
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
          label="订单号"
          min-width="140"
        >
          <template #default="{ row }">
            <span class="mono">{{ row.order_ref }}</span>
          </template>
        </el-table-column>
        <el-table-column
          label="渠道"
          width="150"
        >
          <template #default="{ row }">
            <CarrierBadge :carrier="row.carrier" />
          </template>
        </el-table-column>
        <el-table-column
          label="跟踪号"
          min-width="160"
        >
          <template #default="{ row }">
            <span
              v-if="row.tracking_number"
              class="tracking"
            >
              <router-link
                :to="{ name: 'shipment-detail', params: { id: row.shipment_id } }"
                class="text-link mono"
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
          prop="detail"
          label="说明"
          min-width="260"
          show-overflow-tooltip
        />
        <el-table-column
          label="打开时间"
          width="164"
        >
          <template #default="{ row }">
            <span class="num">{{ formatDateTime(row.opened_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column
          label="解决时间"
          width="164"
        >
          <template #default="{ row }">
            <span class="num placeholder">{{ formatDateTime(row.resolved_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column
          v-if="auth.canOperate"
          label="操作"
          width="130"
          fixed="right"
        >
          <template #default="{ row }">
            <el-button
              v-if="row.state === 'open'"
              link
              type="primary"
              :loading="resolvingId === row.id"
              :disabled="resolvingId !== null"
              @click="resolveAlert(row)"
            >
              标记已解决
            </el-button>
            <span
              v-else
              class="placeholder"
            >—</span>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="暂无告警" />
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
  </div>
</template>

<style scoped>
.load-error {
  margin: 0 16px 12px;
  width: auto;
}
.alerts-table {
  border-top: 1px solid var(--app-border);
}
.tracking {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.placeholder {
  color: var(--app-text-muted);
}
</style>
