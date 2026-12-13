<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { api, errorMessage } from '@/api/client'
import type { components } from '@/api/schema'
import {
  carrierLabel,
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
  return `${version.valid_from} 至 ${version.valid_to ?? '至今'}`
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
    class="tariffs"
  >
    <el-card>
      <template #header>
        <div class="head">
          <span>价目表</span>
          <el-button
            plain
            :loading="loading"
            @click="loadTariffs"
          >
            刷新
          </el-button>
        </div>
      </template>

      <el-alert
        v-if="loadError"
        :title="loadError"
        type="error"
        :closable="false"
        show-icon
      />

      <el-collapse v-else-if="tariffs.length > 0">
        <el-collapse-item
          v-for="(tariff, tariffIndex) in tariffs"
          :key="`${tariff.carrier}/${tariff.service}`"
          :name="String(tariffIndex)"
        >
          <template #title>
            <div class="tariff-title">
              <span class="tariff-name">{{ carrierLabel(tariff.carrier) }} · {{ tariff.name }}</span>
              <span class="muted">{{ tariff.service }}</span>
              <el-tag
                size="small"
                :type="tariff.delivery_mode === 'pickup' ? 'warning' : 'success'"
                effect="plain"
              >
                {{ deliveryLabel(tariff.delivery_mode) }}
              </el-tag>
              <span class="muted">{{ tariff.versions?.length ?? 0 }} 个版本</span>
            </div>
          </template>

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
                type="primary"
                effect="plain"
              >
                生效 {{ validRange(version) }}
              </el-tag>
            </div>

            <el-descriptions
              :column="4"
              size="small"
              border
              class="meta"
            >
              <el-descriptions-item label="最低收费">
                {{ formatEur(version.minimum_charge) }}
              </el-descriptions-item>
              <el-descriptions-item label="最大重量">
                {{ version.max_weight_kg }} kg
              </el-descriptions-item>
              <el-descriptions-item label="最大长度">
                {{ version.max_length_cm ? `${version.max_length_cm} cm` : '不限' }}
              </el-descriptions-item>
              <el-descriptions-item label="体积除数">
                {{ version.volumetric_divisor ?? '—' }}
              </el-descriptions-item>
            </el-descriptions>

            <el-row :gutter="16">
              <el-col
                :xs="24"
                :lg="12"
              >
                <h4 class="section-title">
                  分区价表
                </h4>
                <el-table
                  :data="zoneRows(version)"
                  size="small"
                  border
                >
                  <el-table-column
                    label="分区"
                    min-width="110"
                  >
                    <template #default="{ row }">
                      {{ zoneLabel(row.zone) }}
                    </template>
                  </el-table-column>
                  <el-table-column
                    label="基础价"
                    width="120"
                    align="right"
                  >
                    <template #default="{ row }">
                      {{ formatEur(row.price) }}
                    </template>
                  </el-table-column>
                  <el-table-column
                    label="时效（天）"
                    width="110"
                    align="center"
                  >
                    <template #default="{ row }">
                      {{ row.days ?? '—' }}
                    </template>
                  </el-table-column>
                </el-table>
              </el-col>

              <el-col
                :xs="24"
                :lg="12"
              >
                <h4 class="section-title">
                  重量档
                </h4>
                <el-table
                  v-if="version.weight_rule.type === 'bands'"
                  :data="version.weight_rule.bands ?? []"
                  size="small"
                  border
                >
                  <el-table-column
                    label="最大重量"
                    min-width="120"
                  >
                    <template #default="{ row }">
                      {{ row.max_kg }} kg
                    </template>
                  </el-table-column>
                  <el-table-column
                    label="价格"
                    width="120"
                    align="right"
                  >
                    <template #default="{ row }">
                      {{ formatEur(row.price) }}
                    </template>
                  </el-table-column>
                </el-table>
                <el-descriptions
                  v-else
                  :column="2"
                  size="small"
                  border
                >
                  <el-descriptions-item label="首重">
                    {{ version.weight_rule.first_kg ?? '—' }} kg
                  </el-descriptions-item>
                  <el-descriptions-item label="首重价格">
                    {{ formatEur(version.weight_rule.first_price) }}
                  </el-descriptions-item>
                  <el-descriptions-item label="续重步长">
                    {{ version.weight_rule.step_kg ?? '—' }} kg
                  </el-descriptions-item>
                  <el-descriptions-item label="续重价格">
                    {{ formatEur(version.weight_rule.step_price) }}
                  </el-descriptions-item>
                </el-descriptions>
              </el-col>
            </el-row>

            <h4 class="section-title">
              附加费
            </h4>
            <el-table
              v-if="surchargesOf(version).length > 0"
              :data="surchargesOf(version)"
              size="small"
              border
            >
              <el-table-column
                prop="code"
                label="代码"
                width="140"
              />
              <el-table-column
                prop="label"
                label="名称"
                min-width="140"
              />
              <el-table-column
                label="金额"
                width="110"
                align="right"
              >
                <template #default="{ row }">
                  {{ surchargeValue(row) }}
                </template>
              </el-table-column>
              <el-table-column
                label="适用分区"
                min-width="120"
              >
                <template #default="{ row }">
                  {{ surchargeZones(row) }}
                </template>
              </el-table-column>
            </el-table>
            <el-empty
              v-else
              description="无附加费"
              :image-size="60"
            />
          </div>
        </el-collapse-item>
      </el-collapse>

      <el-empty
        v-else
        description="暂无价目表"
      />
    </el-card>
  </div>
</template>

<style scoped>
.tariffs {
  min-height: 200px;
}
.head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.tariff-title {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  text-align: left;
}
.tariff-name {
  font-weight: 600;
}
.source-line {
  margin-bottom: 12px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.version {
  padding: 12px 0;
  border-top: 1px dashed var(--el-border-color-light);
}
.version-head {
  margin-bottom: 10px;
}
.meta {
  margin-bottom: 12px;
}
.section-title {
  margin: 12px 0 8px;
  font-size: 13px;
  font-weight: 600;
}
.muted {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
</style>
