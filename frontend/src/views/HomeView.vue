<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter, type RouteLocationRaw } from 'vue-router'

import { api, errorMessage } from '@/api/client'
import type { components } from '@/api/schema'
import { useMerchantStore } from '@/stores/merchant'
import { carrierLabel, orderStatusLabel, orderStatusTagType } from '@/utils/labels'

type DashboardSummary = components['schemas']['DashboardSummary']

interface StatCard {
  key: string
  label: string
  hint: string
  value: number
  to: RouteLocationRaw
}

const router = useRouter()
const merchant = useMerchantStore()

const summary = ref<DashboardSummary | null>(null)
const loading = ref(false)
const loadError = ref('')

let loadRun = 0

const cards = computed<StatCard[]>(() => {
  const data = summary.value
  return [
    {
      key: 'pending',
      label: '待出单订单',
      hint: '还没有运单的订单',
      value: data?.pending_orders ?? 0,
      to: { name: 'orders', query: { status: 'none' } },
    },
    {
      key: 'shipped',
      label: '今日出单',
      hint: '今天成功出单的运单',
      value: data?.shipped_today ?? 0,
      to: { name: 'orders', query: { status: 'created' } },
    },
    {
      key: 'failed',
      label: '失败运单',
      hint: '需要人工处理',
      value: data?.failed_shipments ?? 0,
      to: { name: 'orders', query: { status: 'failed' } },
    },
    {
      key: 'unknown',
      label: '待核实（unknown）运单',
      hint: '渠道结果不明确',
      value: data?.unknown_shipments ?? 0,
      to: { name: 'orders', query: { status: 'unknown' } },
    },
    {
      key: 'alerts',
      label: '未解决告警',
      hint: '异常看板中的 open 告警',
      value: data?.open_alerts ?? 0,
      to: { name: 'alerts', query: { state: 'open' } },
    },
  ]
})

const statusRows = computed(() => summary.value?.by_status ?? [])
const carrierRows = computed(() => summary.value?.by_carrier ?? [])
const generatedAt = computed(() => formatDateTime(summary.value?.generated_at))

function formatDateTime(value: string | null | undefined): string {
  if (!value) {
    return '—'
  }
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', { hour12: false })
}

function openCard(card: StatCard): void {
  void router.push(card.to)
}

async function loadSummary(): Promise<void> {
  const run = ++loadRun
  const merchantCode = merchant.currentCode
  if (merchantCode === '') {
    summary.value = null
    loadError.value = '暂无可用商户，请刷新页面重试'
    return
  }
  loading.value = true
  loadError.value = ''
  try {
    const { data, error } = await api.GET('/dashboard/summary', {
      params: { query: { merchant_code: merchantCode } },
    })
    if (run !== loadRun) {
      return
    }
    if (error) {
      loadError.value = errorMessage(error)
      return
    }
    summary.value = data ?? null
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

watch(() => merchant.currentCode, () => void loadSummary(), { immediate: true })
</script>

<template>
  <div
    v-loading="loading"
    class="home"
  >
    <el-card>
      <template #header>
        <div class="head">
          <div class="head-title">
            运营概览
            <span class="muted">商户 {{ merchant.currentCode }}</span>
          </div>
          <div class="head-right">
            <span class="muted">数据生成时间：{{ generatedAt }}</span>
            <el-button
              type="primary"
              plain
              :loading="loading"
              @click="loadSummary"
            >
              刷新
            </el-button>
          </div>
        </div>
      </template>

      <el-alert
        v-if="loadError"
        :title="loadError"
        type="error"
        :closable="false"
        show-icon
        class="load-error"
      />

      <div class="stat-grid">
        <el-card
          v-for="card in cards"
          :key="card.key"
          shadow="hover"
          class="stat-card"
          :class="`stat-${card.key}`"
          role="button"
          tabindex="0"
          @click="openCard(card)"
          @keyup.enter="openCard(card)"
        >
          <div class="stat-label">
            {{ card.label }}
          </div>
          <div class="stat-value">
            {{ card.value }}
          </div>
          <div class="stat-hint">
            {{ card.hint }}
          </div>
        </el-card>
      </div>

      <el-row
        :gutter="16"
        class="distributions"
      >
        <el-col
          :xs="24"
          :lg="12"
        >
          <el-card
            shadow="never"
            class="dist-card"
          >
            <template #header>
              <span>运单状态分布</span>
            </template>
            <el-table
              :data="statusRows"
              size="small"
              border
            >
              <el-table-column
                label="状态"
                min-width="120"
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
                prop="count"
                label="数量"
                width="100"
                align="right"
              />
              <template #empty>
                <el-empty
                  description="暂无运单"
                  :image-size="60"
                />
              </template>
            </el-table>
          </el-card>
        </el-col>
        <el-col
          :xs="24"
          :lg="12"
        >
          <el-card
            shadow="never"
            class="dist-card"
          >
            <template #header>
              <span>渠道分布（已出单）</span>
            </template>
            <el-table
              :data="carrierRows"
              size="small"
              border
            >
              <el-table-column
                label="渠道"
                min-width="180"
              >
                <template #default="{ row }">
                  {{ carrierLabel(row.carrier) }}
                </template>
              </el-table-column>
              <el-table-column
                prop="count"
                label="数量"
                width="100"
                align="right"
              />
              <template #empty>
                <el-empty
                  description="暂无已出单运单"
                  :image-size="60"
                />
              </template>
            </el-table>
          </el-card>
        </el-col>
      </el-row>
    </el-card>
  </div>
</template>

<style scoped>
.home {
  min-height: 200px;
}
.head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.head-title {
  display: flex;
  align-items: baseline;
  gap: 10px;
  font-size: 16px;
  font-weight: 600;
}
.head-right {
  display: flex;
  align-items: center;
  gap: 12px;
}
.muted {
  color: var(--el-text-color-secondary);
  font-size: 12px;
  font-weight: normal;
}
.load-error {
  margin-bottom: 16px;
}
.stat-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
  gap: 12px;
}
.stat-card {
  cursor: pointer;
}
.stat-card :deep(.el-card__body) {
  padding: 16px;
}
.stat-label {
  color: var(--el-text-color-regular);
  font-size: 13px;
}
.stat-value {
  margin: 6px 0 2px;
  font-size: 30px;
  font-weight: 600;
  line-height: 1.2;
}
.stat-hint {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.stat-pending .stat-value {
  color: var(--el-color-primary);
}
.stat-shipped .stat-value {
  color: var(--el-color-success);
}
.stat-failed .stat-value {
  color: var(--el-color-danger);
}
.stat-unknown .stat-value {
  color: var(--el-color-warning);
}
.stat-alerts .stat-value {
  color: var(--el-color-info);
}
.distributions {
  margin-top: 16px;
}
.dist-card {
  margin-bottom: 16px;
}
</style>
