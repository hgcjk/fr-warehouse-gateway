<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { api, errorMessage } from '@/api/client'
import type { components } from '@/api/schema'
import CarrierBadge from '@/components/CarrierBadge.vue'
import {
  DELIVERY_MODE_LABELS,
  type DeliveryMode,
} from '@/utils/labels'

type TariffOut = components['schemas']['TariffOut']
type TariffSurchargeOut = components['schemas']['TariffSurchargeOut']
type TariffVersionOut = components['schemas']['TariffVersionOut']

interface ZoneRow {
  zone: string
  price: string
  days: number | null
}

const ZONE_LABELS: Record<string, string> = {
  mainland: '本土',
  corsica: '科西嘉',
  overseas: '海外省',
}

const tariffs = ref<TariffOut[]>([])
const loading = ref(false)
const loadError = ref('')

function zoneLabel(zone: string): string {
  return ZONE_LABELS[zone] ?? zone
}

function deliveryLabel(mode: DeliveryMode): string {
  return DELIVERY_MODE_LABELS[mode] ?? mode
}

function formatEur(value: string | null | undefined): string {
  if (!value) {
    return '—'
  }
  const [whole = '0', fraction = ''] = value.split('.')
  return `${whole}.${(fraction + '00').slice(0, 2)} €`
}

function validRange(version: TariffVersionOut): string {
  return version.valid_to ? `${version.valid_from} 至 ${version.valid_to}` : `${version.valid_from} 起`
}

/** Today's date in local time as YYYY-MM-DD, for comparing with tariff dates. */
function todayIso(): string {
  const now = new Date()
  const month = String(now.getMonth() + 1).padStart(2, '0')
  const day = String(now.getDate()).padStart(2, '0')
  return `${now.getFullYear()}-${month}-${day}`
}

type VersionState = 'active' | 'upcoming' | 'expired'

function versionState(version: TariffVersionOut): VersionState {
  const today = todayIso()
  if (version.valid_from > today) {
    return 'upcoming'
  }
  if (version.valid_to !== null && version.valid_to < today) {
    return 'expired'
  }
  return 'active'
}

const VERSION_STATE_LABELS: Record<VersionState, string> = {
  active: '生效中',
  upcoming: '待生效',
  expired: '已过期',
}

const VERSION_STATE_TAGS: Record<VersionState, 'success' | 'warning' | 'info'> = {
  active: 'success',
  upcoming: 'warning',
  expired: 'info',
}

function currentVersion(tariff: TariffOut): TariffVersionOut | null {
  const versions = tariff.versions ?? []
  return versions.find((version) => versionState(version) === 'active') ?? null
}

function ruleLabel(version: TariffVersionOut | null): string {
  if (version === null) {
    return '—'
  }
  return version.weight_rule.type === 'bands' ? '重量分档' : '首重 + 续重'
}

function zoneRows(version: TariffVersionOut): ZoneRow[] {
  return Object.entries(version.zones).map(([zone, price]) => ({
    zone,
    price,
    days: version.transit_days[zone] ?? null,
  }))
}

function surchargesOf(version: TariffVersionOut): TariffSurchargeOut[] {
  return version.surcharges ?? []
}

function surchargeValue(item: TariffSurchargeOut): string {
  if (item.amount) {
    return formatEur(item.amount)
  }
  if (item.percent) {
    return `${item.percent}%`
  }
  return '—'
}

function surchargeZones(item: TariffSurchargeOut): string {
  if (!item.zones || item.zones.length === 0) {
    return '全部'
  }
  return item.zones.map(zoneLabel).join('、')
}

async function loadTariffs(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    const { data, error } = await api.GET('/tariffs')
    if (error) {
      tariffs.value = []
      loadError.value = errorMessage(error)
      return
    }
    tariffs.value = data ?? []
  } catch (error) {
    loadError.value = errorMessage(error)
  } finally {
    loading.value = false
  }
}

onMounted(loadTariffs)
</script>

<template>
  <div
    v-loading="loading"
    class="page tariffs"
  >
    <div class="page-head">
      <h2 class="page-head__title">
        价目表
        <span class="muted">{{ tariffs.length }} 个服务 · 币种 EUR · 只读</span>
      </h2>
      <el-button
        :loading="loading"
        @click="loadTariffs"
      >
        刷新
      </el-button>
    </div>

    <el-alert
      v-if="loadError"
      :title="loadError"
      type="error"
      :closable="false"
      show-icon
    />

    <div
      v-else-if="tariffs.length > 0"
      class="panel"
    >
      <el-collapse class="tariff-list">
        <el-collapse-item
          v-for="(tariff, tariffIndex) in tariffs"
          :key="`${tariff.carrier}/${tariff.service}`"
          :name="String(tariffIndex)"
        >
          <template #title>
            <div class="tariff-row">
              <div class="tariff-row__main">
                <CarrierBadge :carrier="tariff.carrier" />
                <span class="tariff-row__name">{{ tariff.name }}</span>
                <span class="mono tariff-row__code">{{ tariff.service }}</span>
              </div>
              <div class="tariff-row__meta">
                <el-tag
                  size="small"
                  :type="tariff.delivery_mode === 'pickup' ? 'warning' : 'success'"
                >
                  {{ deliveryLabel(tariff.delivery_mode) }}
                </el-tag>
                <span class="chip">{{ ruleLabel(currentVersion(tariff)) }}</span>
                <span class="chip num">{{
                  currentVersion(tariff) ? `≤ ${currentVersion(tariff)?.max_weight_kg} kg` : '—'
                }}</span>
                <span class="chip num">{{ tariff.versions?.length ?? 0 }} 个版本</span>
                <el-tag
                  size="small"
                  :type="currentVersion(tariff) ? 'success' : 'info'"
                >
                  {{ currentVersion(tariff) ? '生效中' : '无生效版本' }}
                </el-tag>
              </div>
            </div>
          </template>

          <div class="tariff-body">
            <div class="source-line">
              价格来源：{{ tariff.source }}
            </div>

            <div
              v-for="version in tariff.versions ?? []"
              :key="`${tariff.service}-${version.valid_from}`"
              class="version"
            >
              <div class="version-head">
                <el-tag
                  size="small"
                  :type="VERSION_STATE_TAGS[versionState(version)]"
                >
                  {{ VERSION_STATE_LABELS[versionState(version)] }}
                </el-tag>
                <span class="num version-range">{{ validRange(version) }}</span>
                <span class="kv">最低收费 <b class="num">{{ formatEur(version.minimum_charge) }}</b></span>
                <span class="kv">最大重量 <b class="num">{{ version.max_weight_kg }} kg</b></span>
                <span class="kv">最大长度 <b class="num">{{ version.max_length_cm ? `${version.max_length_cm} cm` : '不限' }}</b></span>
                <span class="kv">体积除数 <b class="num">{{ version.volumetric_divisor ?? '—' }}</b></span>
              </div>

              <div class="version-grid">
                <div class="mini">
                  <h4 class="mini__title">
                    分区价表
                  </h4>
                  <table class="rate-table">
                    <thead>
                      <tr>
                        <th>分区</th>
                        <th class="r">
                          基础价
                        </th>
                        <th class="r">
                          时效（天）
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr
                        v-for="row in zoneRows(version)"
                        :key="row.zone"
                      >
                        <td>{{ zoneLabel(row.zone) }}</td>
                        <td class="r num">
                          {{ formatEur(row.price) }}
                        </td>
                        <td class="r num">
                          {{ row.days ?? '—' }}
                        </td>
                      </tr>
                    </tbody>
                  </table>
                </div>

                <div class="mini">
                  <h4 class="mini__title">
                    {{ version.weight_rule.type === 'bands' ? '重量档' : '首重 / 续重' }}
                  </h4>
                  <table
                    v-if="version.weight_rule.type === 'bands'"
                    class="rate-table"
                  >
                    <thead>
                      <tr>
                        <th>重量上限</th>
                        <th class="r">
                          价格
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr
                        v-for="band in version.weight_rule.bands ?? []"
                        :key="band.max_kg"
                      >
                        <td class="num">
                          ≤ {{ band.max_kg }} kg
                        </td>
                        <td class="r num">
                          {{ formatEur(band.price) }}
                        </td>
                      </tr>
                    </tbody>
                  </table>
                  <table
                    v-else
                    class="rate-table"
                  >
                    <tbody>
                      <tr>
                        <td>首重</td>
                        <td class="r num">
                          {{ version.weight_rule.first_kg ?? '—' }} kg
                        </td>
                        <td class="r num">
                          {{ formatEur(version.weight_rule.first_price) }}
                        </td>
                      </tr>
                      <tr>
                        <td>续重（每档）</td>
                        <td class="r num">
                          {{ version.weight_rule.step_kg ?? '—' }} kg
                        </td>
                        <td class="r num">
                          {{ formatEur(version.weight_rule.step_price) }}
                        </td>
                      </tr>
                    </tbody>
                  </table>
                </div>

                <div class="mini">
                  <h4 class="mini__title">
                    附加费
                  </h4>
                  <table
                    v-if="surchargesOf(version).length > 0"
                    class="rate-table"
                  >
                    <thead>
                      <tr>
                        <th>名称</th>
                        <th class="r">
                          金额
                        </th>
                        <th>适用分区</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr
                        v-for="item in surchargesOf(version)"
                        :key="item.code"
                      >
                        <td :title="item.code">
                          {{ item.label }}
                        </td>
                        <td class="r num">
                          {{ surchargeValue(item) }}
                        </td>
                        <td>{{ surchargeZones(item) }}</td>
                      </tr>
                    </tbody>
                  </table>
                  <p
                    v-else
                    class="none"
                  >
                    无附加费
                  </p>
                </div>
              </div>
            </div>
          </div>
        </el-collapse-item>
      </el-collapse>
    </div>

    <div
      v-else
      class="panel"
    >
      <el-empty description="暂无价目表" />
    </div>
  </div>
</template>

<style scoped>
.tariffs {
  min-height: 200px;
}
.tariff-list {
  --el-collapse-header-height: 56px;
  --el-collapse-header-bg-color: transparent;
  --el-collapse-content-bg-color: transparent;
  --el-collapse-border-color: var(--app-border);
  border-top: none;
  border-bottom: none;
}
.tariff-list :deep(.el-collapse-item__header) {
  padding: 0 16px 0 18px;
}
/* Give every title the same width so the summary columns line up row to row. */
.tariff-list :deep(.el-collapse-item__title) {
  flex: 1 1 0;
  min-width: 0;
  overflow: hidden;
}
.tariff-list :deep(.el-collapse-item:last-child .el-collapse-item__header),
.tariff-list :deep(.el-collapse-item:last-child .el-collapse-item__wrap) {
  border-bottom: none;
}
.tariff-list :deep(.el-collapse-item__content) {
  padding-bottom: 0;
}
.tariff-row {
  display: flex;
  flex: 1;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  min-width: 0;
  padding-right: 12px;
}
.tariff-row__main {
  display: flex;
  flex: 1;
  align-items: center;
  gap: 10px;
  min-width: 0;
  overflow: hidden;
}
.tariff-row__name {
  font-weight: 600;
  white-space: nowrap;
}
.tariff-row__code {
  overflow: hidden;
  text-overflow: ellipsis;
  color: var(--app-text-muted);
  white-space: nowrap;
}
/* Fixed columns so delivery mode, rule, weight, versions and state line up across rows. */
.tariff-row__meta {
  display: grid;
  grid-template-columns: 76px 92px 72px 72px 92px;
  align-items: center;
  justify-items: start;
  column-gap: 10px;
  flex-shrink: 0;
}
.chip {
  display: inline-flex;
  align-items: center;
  height: 22px;
  padding: 0 8px;
  border-radius: 999px;
  background: var(--app-bg-elevated);
  color: var(--app-text-secondary);
  font-size: 12px;
  line-height: 1;
  white-space: nowrap;
}
.tariff-body {
  padding: 0 18px 16px;
  background: color-mix(in srgb, var(--app-bg-elevated) 35%, var(--app-bg-surface));
  border-top: 1px solid var(--app-border);
}
.source-line {
  padding-top: 12px;
  color: var(--app-text-muted);
  font-size: 12px;
}
.version {
  padding-top: 14px;
}
.version + .version {
  margin-top: 14px;
  border-top: 1px dashed var(--app-border);
}
.version-head {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
  margin-bottom: 12px;
  font-size: 12.5px;
}
.version-range {
  color: var(--app-text-primary);
  font-weight: 500;
}
.kv {
  color: var(--app-text-muted);
}
.kv b {
  margin-left: 4px;
  color: var(--app-text-primary);
  font-weight: 500;
}
.version-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 12px;
}
.mini {
  padding: 10px 12px 6px;
  border: 1px solid var(--app-border);
  border-radius: 8px;
  background: var(--app-bg-surface);
  min-width: 0;
}
.mini__title {
  margin: 0 0 6px;
  color: var(--app-text-secondary);
  font-size: 12px;
  font-weight: 500;
}
.rate-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12.5px;
}
.rate-table th {
  padding: 4px 0;
  color: var(--app-text-muted);
  font-weight: normal;
  text-align: left;
  border-bottom: 1px solid var(--app-border);
}
.rate-table td {
  padding: 5px 0;
  border-bottom: 1px solid color-mix(in srgb, var(--app-border) 55%, transparent);
}
.rate-table tr:last-child td {
  border-bottom: none;
}
.rate-table .r {
  text-align: right;
  padding-left: 8px;
}
.none {
  margin: 6px 0 8px;
  color: var(--app-text-muted);
  font-size: 12.5px;
}

@media (width <= 1000px) {
  .tariff-row {
    flex-direction: column;
    align-items: flex-start;
    gap: 4px;
    padding: 8px 12px 8px 0;
  }
  .tariff-list {
    --el-collapse-header-height: auto;
  }
}
</style>
