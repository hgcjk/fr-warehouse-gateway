<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter, type RouteLocationRaw } from 'vue-router'

import { api, errorMessage } from '@/api/client'
import type { components } from '@/api/schema'
import AppIcon from '@/components/AppIcon.vue'
import CarrierBadge from '@/components/CarrierBadge.vue'
import ShipmentStatusDrawer from '@/components/ShipmentStatusDrawer.vue'
import type { IconName } from '@/components/icons'
import { useMerchantStore } from '@/stores/merchant'
import { orderStatusLabel, orderStatusTagType } from '@/utils/labels'

type DashboardSummary = components['schemas']['DashboardSummary']
type ShipmentStatus = components['schemas']['ShipmentOut']['status']

interface StatCard {
  key: string
  label: string
  hint: string
  value: number
  to: RouteLocationRaw
  icon: IconName
  /** Colour family of the card. */
  tone: 'brand' | 'success' | 'danger' | 'warning'
  /** Problem metrics are highlighted when above zero. */
  problem: boolean
}

interface ShareRow {
  key: string
  count: number
  percent: number
}

const router = useRouter()
const merchant = useMerchantStore()

const summary = ref<DashboardSummary | null>(null)
const loading = ref(false)
const loadError = ref('')
const drawerVisible = ref(false)
const drawerStatus = ref<ShipmentStatus | null>(null)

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
      icon: 'package',
      tone: 'brand',
      problem: false,
    },
    {
      key: 'shipped',
      label: '今日出单',
      hint: '今天成功出单的运单',
      value: data?.shipped_today ?? 0,
      to: { name: 'orders', query: { status: 'created' } },
      icon: 'truck',
      tone: 'success',
      problem: false,
    },
    {
      key: 'failed',
      label: '失败运单',
      hint: '需要人工处理',
      value: data?.failed_shipments ?? 0,
      to: { name: 'orders', query: { status: 'failed' } },
      icon: 'xCircle',
      tone: 'danger',
      problem: true,
    },
    {
      key: 'unknown',
      label: '待核实运单',
      hint: '渠道结果不明确（unknown）',
      value: data?.unknown_shipments ?? 0,
      to: { name: 'orders', query: { status: 'unknown' } },
      icon: 'help',
      tone: 'warning',
      problem: true,
    },
    {
      key: 'alerts',
      label: '未解决告警',
      hint: '异常看板中的 open 告警',
      value: data?.open_alerts ?? 0,
      to: { name: 'alerts', query: { state: 'open' } },
      icon: 'bell',
      tone: 'danger',
      problem: true,
    },
  ]
})

function withShare(rows: { key: string; count: number }[]): ShareRow[] {
  const total = rows.reduce((sum, row) => sum + row.count, 0)
  return [...rows]
    .sort((a, b) => b.count - a.count)
    .map((row) => ({ ...row, percent: total > 0 ? (row.count / total) * 100 : 0 }))
}

const statusRows = computed(() =>
  withShare((summary.value?.by_status ?? []).map((row) => ({ key: row.status, count: row.count }))),
)
const carrierRows = computed(() =>
  withShare((summary.value?.by_carrier ?? []).map((row) => ({ key: row.carrier, count: row.count }))),
)
const statusTotal = computed(() => statusRows.value.reduce((sum, row) => sum + row.count, 0))
const carrierTotal = computed(() => carrierRows.value.reduce((sum, row) => sum + row.count, 0))

function formatPercent(value: number): string {
  return value >= 10 || value === 0 ? `${Math.round(value)}%` : `${value.toFixed(1)}%`
}

function cardState(card: StatCard): string {
  if (card.value === 0) {
    return 'is-zero'
  }
  return card.problem ? 'is-alarm' : ''
}
const generatedAt = computed(() => formatDateTime(summary.value?.generated_at))

function formatDateTime(value: string | null | undefined): string {
  if (!value) {
    return '—'
  }
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', { hour12: false })
}

/** Status rows open a drawer listing those shipments (cancelled ones are history). */
function openStatus(status: string): void {
  drawerStatus.value = status as ShipmentStatus
  drawerVisible.value = true
}

/** Carrier rows jump to the orders page filtered to shipped orders of that carrier. */
function openCarrier(carrier: string): void {
  void router.push({ name: 'orders', query: { status: 'created', carrier } })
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
    class="page home"
  >
    <div class="page-head">
      <h2 class="page-head__title">
        运营概览
        <span class="muted">商户 {{ merchant.currentCode }}</span>
      </h2>
      <div class="page-head__actions">
        <span class="muted num">数据生成于 {{ generatedAt }}</span>
        <el-button
          :loading="loading"
          @click="loadSummary"
        >
          刷新
        </el-button>
      </div>
    </div>

    <el-alert
      v-if="loadError"
      :title="loadError"
      type="error"
      :closable="false"
      show-icon
    />

    <div class="stat-grid">
      <div
        v-for="card in cards"
        :key="card.key"
        class="panel stat"
        :class="[`tone-${card.tone}`, cardState(card)]"
        role="button"
        tabindex="0"
        @click="openCard(card)"
        @keyup.enter="openCard(card)"
      >
        <div class="stat__top">
          <span class="stat__label">{{ card.label }}</span>
          <span class="stat__icon">
            <AppIcon
              :name="card.icon"
              :size="18"
            />
          </span>
        </div>
        <div class="stat__value num">
          {{ card.value }}
        </div>
        <div class="stat__hint">
          {{ card.hint }}
        </div>
      </div>
    </div>

    <div class="dist-grid">
      <section class="panel">
        <header class="panel__head">
          <span>运单状态分布</span>
          <span class="muted num">共 {{ statusTotal }} 单</span>
        </header>
        <div class="panel__body">
          <ul
            v-if="statusRows.length > 0"
            class="share-list"
          >
            <li
              v-for="row in statusRows"
              :key="row.key"
              class="share is-clickable"
              role="button"
              tabindex="0"
              :title="`查看${orderStatusLabel(row.key)}的运单明细`"
              @click="openStatus(row.key)"
              @keyup.enter="openStatus(row.key)"
            >
              <div class="share__label">
                <el-tag
                  :type="orderStatusTagType(row.key)"
                  size="small"
                >
                  {{ orderStatusLabel(row.key) }}
                </el-tag>
              </div>
              <div class="share__bar">
                <span
                  class="share__fill"
                  :class="`fill-${orderStatusTagType(row.key)}`"
                  :style="{ width: `${row.percent}%` }"
                />
              </div>
              <div class="share__value num">
                {{ row.count }}<span class="share__pct">{{ formatPercent(row.percent) }}</span>
              </div>
              <AppIcon
                name="chevronRight"
                :size="14"
                class="share__arrow"
              />
            </li>
          </ul>
          <el-empty
            v-else
            description="暂无运单"
            :image-size="60"
          />
        </div>
      </section>

      <section class="panel">
        <header class="panel__head">
          <span>渠道分布（已出单）<span class="muted num head-count">共 {{ carrierTotal }} 单</span></span>
          <router-link
            :to="{ name: 'tariffs' }"
            class="head-link"
          >
            查看价目表
            <AppIcon
              name="chevronRight"
              :size="13"
            />
          </router-link>
        </header>
        <div class="panel__body">
          <ul
            v-if="carrierRows.length > 0"
            class="share-list"
          >
            <li
              v-for="row in carrierRows"
              :key="row.key"
              class="share is-clickable"
              role="button"
              tabindex="0"
              title="在订单页查看该渠道的已出单订单"
              @click="openCarrier(row.key)"
              @keyup.enter="openCarrier(row.key)"
            >
              <div class="share__label">
                <CarrierBadge :carrier="row.key" />
              </div>
              <div class="share__bar">
                <span
                  class="share__fill fill-primary"
                  :style="{ width: `${row.percent}%` }"
                />
              </div>
              <div class="share__value num">
                {{ row.count }}<span class="share__pct">{{ formatPercent(row.percent) }}</span>
              </div>
              <AppIcon
                name="chevronRight"
                :size="14"
                class="share__arrow"
              />
            </li>
          </ul>
          <el-empty
            v-else
            description="暂无已出单运单"
            :image-size="60"
          />
        </div>
      </section>
    </div>

    <ShipmentStatusDrawer
      v-model="drawerVisible"
      :status="drawerStatus"
    />
  </div>
</template>

<style scoped>
.home {
  min-height: 200px;
}

/* ---------- KPI cards ---------- */
.stat-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
  gap: var(--app-gap);
}
.stat {
  --tone: var(--app-brand);
  --tone-soft: var(--app-brand-soft);
  position: relative;
  overflow: hidden;
  padding: 16px 18px 14px;
  cursor: pointer;
  transition:
    border-color 0.15s,
    transform 0.15s;
}
.stat::before {
  content: '';
  position: absolute;
  inset: 0 0 auto;
  height: 3px;
  background: var(--tone);
  opacity: 0.85;
}
.stat:hover,
.stat:focus-visible {
  border-color: color-mix(in srgb, var(--tone) 45%, var(--app-border));
  outline: none;
}
.tone-success {
  --tone: var(--app-success);
  --tone-soft: var(--app-success-soft);
}
.tone-danger {
  --tone: var(--app-danger);
  --tone-soft: var(--app-danger-soft);
}
.tone-warning {
  --tone: var(--app-warning);
  --tone-soft: var(--app-warning-soft);
}
.stat__top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.stat__label {
  color: var(--app-text-secondary);
  font-size: 13px;
}
.stat__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border-radius: 8px;
  color: var(--tone);
  background: var(--tone-soft);
}
.stat__value {
  margin: 8px 0 2px;
  font-size: 30px;
  font-weight: 600;
  line-height: 1.15;
  color: var(--app-text-primary);
}
.stat__hint {
  color: var(--app-text-muted);
  font-size: 12px;
}
/* Zero values are neutral: no colour strip, grey number and icon. */
.stat.is-zero {
  --tone: var(--app-text-muted);
  --tone-soft: var(--app-info-soft);
}
.stat.is-zero::before {
  opacity: 0.25;
}
.stat.is-zero .stat__value {
  color: var(--app-text-muted);
}
/* Problem metrics above zero draw attention. */
.stat.is-alarm {
  border-color: color-mix(in srgb, var(--tone) 40%, var(--app-border));
  background: color-mix(in srgb, var(--tone) 5%, var(--app-bg-surface));
}
.stat.is-alarm .stat__value {
  color: var(--tone);
}

/* ---------- Distributions ---------- */
.dist-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(380px, 1fr));
  gap: var(--app-gap);
}
.share-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 0;
  list-style: none;
}
.share-list {
  margin: -4px -10px;
}
.share {
  display: grid;
  grid-template-columns: 150px 1fr 96px 14px;
  align-items: center;
  gap: 12px;
  padding: 7px 10px;
  border-radius: 8px;
}
.share.is-clickable {
  cursor: pointer;
  transition: background 0.15s;
}
.share.is-clickable:hover,
.share.is-clickable:focus-visible {
  background: var(--app-bg-elevated);
  outline: none;
}
.share__arrow {
  color: var(--app-text-muted);
  opacity: 0;
  transform: translateX(-4px);
  transition:
    opacity 0.15s,
    transform 0.15s;
}
.share.is-clickable:hover .share__arrow,
.share.is-clickable:focus-visible .share__arrow {
  opacity: 1;
  transform: none;
}
.head-count {
  margin-left: 8px;
}
.head-link {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  color: var(--app-text-secondary);
  font-size: 12.5px;
  font-weight: normal;
  text-decoration: none;
}
.head-link:hover {
  color: var(--app-brand);
}
.share__label {
  min-width: 0;
}
.share__bar {
  height: 8px;
  border-radius: 999px;
  background: var(--app-bg-elevated);
  overflow: hidden;
}
.share__fill {
  display: block;
  height: 100%;
  min-width: 4px;
  border-radius: 999px;
  background: var(--app-brand);
  transition: width 0.4s ease;
}
.fill-success {
  background: var(--app-success);
}
.fill-warning {
  background: var(--app-warning);
}
.fill-danger {
  background: var(--app-danger);
}
.fill-info {
  background: var(--app-text-muted);
}
.share__value {
  text-align: right;
  font-size: 14px;
  font-weight: 600;
}
.share__pct {
  display: inline-block;
  min-width: 44px;
  margin-left: 6px;
  color: var(--app-text-muted);
  font-size: 12px;
  font-weight: normal;
}
</style>
