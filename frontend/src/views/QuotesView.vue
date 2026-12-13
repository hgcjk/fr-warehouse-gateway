<script setup lang="ts">
import type { FormInstance, FormItemRule, FormRules } from 'element-plus'
import { computed, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { api, errorMessage } from '@/api/client'
import type { components } from '@/api/schema'
import CreateShipmentDialog from '@/components/CreateShipmentDialog.vue'
import { useAuthStore } from '@/stores/auth'
import { carrierLabel, DELIVERY_MODE_LABELS } from '@/utils/labels'

type BreakdownLineOut = components['schemas']['BreakdownLineOut']
type QuoteOut = components['schemas']['QuoteOut']
type QuoteRequest = components['schemas']['QuoteRequest']
type QuoteResponse = components['schemas']['QuoteResponse']

interface QuoteForm {
  weightKg: string
  lengthCm: string
  widthCm: string
  heightCm: string
  postcode: string
  deliveryMode: '' | 'home' | 'pickup'
  quoteDate: string
  carriers: string[]
}

/** Carrier codes accepted by POST /quotes. */
const CARRIER_VALUES: string[] = [
  'colissimo',
  'mondial_relay',
  'chronopost',
  'dpd',
  'gls',
]

const ZONE_LABELS: Record<QuoteResponse['zone'], string> = {
  mainland: '本土',
  corsica: '科西嘉',
  overseas: '海外省',
  unsupported: '不支持',
}

const STEP_LABELS: Record<BreakdownLineOut['step'], string> = {
  weight: '重量',
  rounding: '取整',
  zone: '分区',
  surcharge: '附加费',
  minimum: '最低价',
}

const auth = useAuthStore()
const formRef = ref<FormInstance>()
const form = reactive<QuoteForm>({
  weightKg: '',
  lengthCm: '',
  widthCm: '',
  heightCm: '',
  postcode: '',
  deliveryMode: '',
  quoteDate: todayInParis(),
  carriers: [],
})

const quoteLoading = ref(false)
const quoteError = ref('')
const quote = ref<QuoteResponse | null>(null)

const dialogVisible = ref(false)
const selectedQuote = ref<QuoteOut | null>(null)

function isPositiveNumber(text: string): boolean {
  const value = Number(text)
  return text.trim() !== '' && Number.isFinite(value) && value > 0 && value <= 1000
}

const weightRule: FormItemRule = {
  validator: (_rule, value, callback) => {
    if (isPositiveNumber(String(value ?? ''))) {
      callback()
      return
    }
    callback(new Error('重量必须在 0–1000 kg 之间'))
  },
  trigger: 'blur',
}

const dimensionRule: FormItemRule = {
  validator: (_rule, value, callback) => {
    const text = String(value ?? '').trim()
    if (text === '' || isPositiveNumber(text)) {
      callback()
      return
    }
    callback(new Error('尺寸必须在 0–1000 cm 之间'))
  },
  trigger: 'blur',
}

const postcodeRule: FormItemRule = {
  validator: (_rule, value, callback) => {
    const text = String(value ?? '').trim()
    if (text.length >= 4 && text.length <= 10) {
      callback()
      return
    }
    callback(new Error('邮编长度必须是 4–10 位'))
  },
  trigger: 'blur',
}

const rules: FormRules<QuoteForm> = {
  weightKg: [{ required: true, message: '请输入重量', trigger: 'blur' }, weightRule],
  lengthCm: [dimensionRule],
  widthCm: [dimensionRule],
  heightCm: [dimensionRule],
  postcode: [
    { required: true, message: '请输入目的地邮编', trigger: 'blur' },
    postcodeRule,
  ],
}

const route = useRoute()
const router = useRouter()

function queryText(key: string): string {
  const value = route.query[key]
  return typeof value === 'string' ? value : ''
}

/** Today in the business timezone used by the rating backend. */
function todayInParis(): string {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Europe/Paris',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(new Date())
  const part = (type: string): string =>
    parts.find((item) => item.type === type)?.value ?? ''
  return `${part('year')}-${part('month')}-${part('day')}`
}

function parseCarriers(value: unknown): string[] {
  const text = typeof value === 'string' ? value : ''
  return text
    .split(',')
    .map((item) => item.trim())
    .filter((item) => CARRIER_VALUES.includes(item))
}

const orderRef = computed(() => queryText('order_ref'))

/** Prefill the form when the orders page sends the parcel details as query. */
function applyQueryPrefill(): void {
  const weight = queryText('weight_kg')
  if (weight !== '') {
    form.weightKg = weight
  }
  const length = queryText('length_cm')
  if (length !== '') {
    form.lengthCm = length
  }
  const width = queryText('width_cm')
  if (width !== '') {
    form.widthCm = width
  }
  const height = queryText('height_cm')
  if (height !== '') {
    form.heightCm = height
  }
  const postcode = queryText('postcode')
  if (postcode !== '') {
    form.postcode = postcode
  }
  const quoteDate = queryText('quote_date')
  form.quoteDate = quoteDate !== '' ? quoteDate : todayInParis()
  form.carriers = parseCarriers(route.query.carriers)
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

/** Mirror the quote options to the URL without dropping the parcel prefill. */
function writeQuery(): void {
  const current = normalizedRouteQuery()
  const next: Record<string, string> = { ...current }
  if (form.quoteDate !== '') {
    next.quote_date = form.quoteDate
  } else {
    delete next.quote_date
  }
  if (form.carriers.length > 0) {
    next.carriers = form.carriers.join(',')
  } else {
    delete next.carriers
  }
  if (sameQuery(next, current)) {
    return
  }
  void router.replace({ query: next })
}

function onQuoteOptionChange(): void {
  writeQuery()
}

// Parcel fields are applied once on entry; later URL updates only mirror the
// quote options, so changing them does not reset fields the user is editing.
applyQueryPrefill()
watch(
  () => [queryText('quote_date'), queryText('carriers')] as const,
  () => {
    const quoteDate = queryText('quote_date')
    form.quoteDate = quoteDate !== '' ? quoteDate : todayInParis()
    form.carriers = parseCarriers(route.query.carriers)
  },
)

function zoneLabel(zone: QuoteResponse['zone']): string {
  return ZONE_LABELS[zone] ?? zone
}

function deliveryLabel(mode: QuoteOut['delivery_mode']): string {
  return DELIVERY_MODE_LABELS[mode] ?? mode
}

function stepLabel(step: BreakdownLineOut['step']): string {
  return STEP_LABELS[step] ?? step
}

function toCents(value: string): number {
  const [whole = '0', fraction = ''] = value.split('.')
  return Number(whole) * 100 + Number((fraction + '00').slice(0, 2))
}

function formatEur(value: string): string {
  const [whole = '0', fraction = ''] = value.split('.')
  return `${whole}.${(fraction + '00').slice(0, 2)}`
}

const cheapestCents = computed(() => {
  const prices = quote.value?.available.map((item) => toCents(item.price_eur)) ?? []
  return prices.length > 0 ? Math.min(...prices) : null
})

function isCheapest(price: string): boolean {
  return cheapestCents.value !== null && toCents(price) === cheapestCents.value
}

async function compare() {
  if (!formRef.value) {
    return
  }
  try {
    await formRef.value.validate()
  } catch {
    return
  }

  quoteLoading.value = true
  quoteError.value = ''
  try {
    const body: QuoteRequest = {
      weight_kg: form.weightKg.trim(),
      postcode: form.postcode.trim(),
      country: 'FR',
      delivery_mode: form.deliveryMode === '' ? null : form.deliveryMode,
      quote_date: form.quoteDate === '' ? null : form.quoteDate,
    }
    if (form.carriers.length > 0) {
      body.carriers = [...form.carriers]
    }
    const length = form.lengthCm.trim()
    const width = form.widthCm.trim()
    const height = form.heightCm.trim()
    if (length !== '') {
      body.length_cm = length
    }
    if (width !== '') {
      body.width_cm = width
    }
    if (height !== '') {
      body.height_cm = height
    }

    const { data, error } = await api.POST('/quotes', { body })
    if (error) {
      quote.value = null
      quoteError.value = errorMessage(error)
      return
    }
    quote.value = data ?? null
  } catch (error) {
    quote.value = null
    quoteError.value = errorMessage(error)
  } finally {
    quoteLoading.value = false
  }
}

function openCreate(row: QuoteOut) {
  selectedQuote.value = row
  dialogVisible.value = true
}
</script>

<template>
  <div class="quotes">
    <el-card>
      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-width="100px"
      >
        <el-row :gutter="16">
          <el-col
            :xs="24"
            :sm="12"
            :lg="8"
          >
            <el-form-item
              label="重量 (kg)"
              prop="weightKg"
            >
              <el-input
                v-model="form.weightKg"
                placeholder="例如 2.3"
                clearable
              />
            </el-form-item>
          </el-col>
          <el-col
            :xs="24"
            :sm="12"
            :lg="8"
          >
            <el-form-item
              label="长 (cm)"
              prop="lengthCm"
            >
              <el-input
                v-model="form.lengthCm"
                placeholder="可选"
                clearable
              />
            </el-form-item>
          </el-col>
          <el-col
            :xs="24"
            :sm="12"
            :lg="8"
          >
            <el-form-item
              label="宽 (cm)"
              prop="widthCm"
            >
              <el-input
                v-model="form.widthCm"
                placeholder="可选"
                clearable
              />
            </el-form-item>
          </el-col>
          <el-col
            :xs="24"
            :sm="12"
            :lg="8"
          >
            <el-form-item
              label="高 (cm)"
              prop="heightCm"
            >
              <el-input
                v-model="form.heightCm"
                placeholder="可选"
                clearable
              />
            </el-form-item>
          </el-col>
          <el-col
            :xs="24"
            :sm="12"
            :lg="8"
          >
            <el-form-item
              label="目的地邮编"
              prop="postcode"
            >
              <el-input
                v-model="form.postcode"
                placeholder="例如 20000"
                clearable
              />
            </el-form-item>
          </el-col>
          <el-col
            :xs="24"
            :sm="12"
            :lg="8"
          >
            <el-form-item
              label="派送方式"
              prop="deliveryMode"
            >
              <el-select
                v-model="form.deliveryMode"
                placeholder="全部"
              >
                <el-option
                  label="全部"
                  value=""
                />
                <el-option
                  label="送货上门"
                  value="home"
                />
                <el-option
                  label="自提点"
                  value="pickup"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col
            :xs="24"
            :sm="12"
            :lg="8"
          >
            <el-form-item
              label="报价日期"
              prop="quoteDate"
            >
              <el-date-picker
                v-model="form.quoteDate"
                type="date"
                value-format="YYYY-MM-DD"
                placeholder="默认今天"
                :clearable="false"
                style="width: 100%"
                @change="onQuoteOptionChange"
              />
            </el-form-item>
          </el-col>
          <el-col
            :xs="24"
            :sm="12"
            :lg="8"
          >
            <el-form-item
              label="渠道"
              prop="carriers"
            >
              <el-select
                v-model="form.carriers"
                multiple
                filterable
                clearable
                collapse-tags
                collapse-tags-tooltip
                placeholder="全部渠道（不选即全部）"
                style="width: 100%"
                @change="onQuoteOptionChange"
              >
                <el-option
                  v-for="item in CARRIER_VALUES"
                  :key="item"
                  :label="carrierLabel(item)"
                  :value="item"
                />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item>
          <el-button
            type="primary"
            :loading="quoteLoading"
            @click="compare"
          >
            比价
          </el-button>
        </el-form-item>
      </el-form>

      <el-alert
        v-if="quoteError"
        :title="quoteError"
        type="error"
        :closable="false"
        show-icon
        class="quote-error"
      />
    </el-card>

    <el-card v-if="quote">
      <div class="zone-line">
        <span>目的地分区：</span>
        <el-tag
          :type="quote.zone === 'unsupported' ? 'danger' : 'info'"
          effect="plain"
        >
          {{ zoneLabel(quote.zone) }}
        </el-tag>
        <span class="muted">所用报价日期 {{ quote.quote_date }}</span>
      </div>

      <el-table
        v-if="quote.available.length > 0"
        :data="quote.available"
        border
        stripe
      >
        <el-table-column type="expand">
          <template #default="{ row }">
            <div class="breakdown">
              <el-table
                :data="row.breakdown"
                size="small"
              >
                <el-table-column
                  label="步骤"
                  width="120"
                >
                  <template #default="scope">
                    {{ stepLabel(scope.row.step) }}
                  </template>
                </el-table-column>
                <el-table-column
                  prop="label"
                  label="说明"
                />
                <el-table-column
                  label="金额 €"
                  width="120"
                  align="right"
                >
                  <template #default="scope">
                    {{ formatEur(scope.row.amount) }}
                  </template>
                </el-table-column>
              </el-table>
            </div>
          </template>
        </el-table-column>
        <el-table-column
          prop="carrier"
          label="渠道"
          min-width="110"
        />
        <el-table-column
          label="服务"
          min-width="160"
        >
          <template #default="{ row }">
            <div>{{ row.service_name }}</div>
            <div class="muted">
              {{ row.service }}
            </div>
          </template>
        </el-table-column>
        <el-table-column
          label="派送方式"
          width="110"
        >
          <template #default="{ row }">
            <el-tag
              :type="row.delivery_mode === 'pickup' ? 'warning' : 'success'"
              effect="plain"
            >
              {{ deliveryLabel(row.delivery_mode) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column
          label="价格 €"
          width="180"
          align="right"
        >
          <template #default="{ row }">
            <div class="price-cell">
              <span>{{ formatEur(row.price_eur) }}</span>
              <el-tag
                v-if="isCheapest(row.price_eur)"
                type="danger"
                size="small"
              >
                最低价
              </el-tag>
            </div>
          </template>
        </el-table-column>
        <el-table-column
          label="时效（天）"
          width="110"
          align="center"
        >
          <template #default="{ row }">
            {{ row.transit_days ?? '—' }}
          </template>
        </el-table-column>
        <el-table-column
          label="计费重 kg"
          width="120"
          align="right"
        >
          <template #default="{ row }">
            {{ row.chargeable_weight_kg }}
          </template>
        </el-table-column>
        <el-table-column
          label="操作"
          width="110"
          fixed="right"
        >
          <template #default="{ row }">
            <el-tooltip
              :content="auth.canOperate ? '使用该渠道出单' : '只读账号不能出单'"
              placement="top"
            >
              <span>
                <el-button
                  type="primary"
                  size="small"
                  :disabled="!auth.canOperate"
                  @click="openCreate(row)"
                >
                  出单
                </el-button>
              </span>
            </el-tooltip>
          </template>
        </el-table-column>
      </el-table>
      <el-empty
        v-else
        description="没有可用报价"
      />

      <div
        v-if="quote.unavailable.length > 0"
        class="unavailable"
      >
        <h4>不可用渠道</h4>
        <ul>
          <li
            v-for="item in quote.unavailable"
            :key="`${item.carrier}/${item.service}`"
          >
            <span class="unavailable-channel">{{ item.carrier }} · {{ item.service_name }}</span>
            <span class="unavailable-reason">{{ item.reason }}（{{ item.reason_code }}）</span>
          </li>
        </ul>
      </div>
    </el-card>

    <CreateShipmentDialog
      v-model="dialogVisible"
      :quote="selectedQuote"
      :order-ref="orderRef"
    />
  </div>
</template>

<style scoped>
.quotes {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.quote-error {
  margin-top: 4px;
}
.zone-line {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
}
.muted {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.price-cell {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 6px;
}
.breakdown {
  padding: 8px 24px;
}
.unavailable {
  margin-top: 16px;
  color: var(--el-text-color-secondary);
}
.unavailable h4 {
  margin: 0 0 8px;
  font-size: 14px;
  font-weight: normal;
}
.unavailable ul {
  margin: 0;
  padding-left: 18px;
}
.unavailable li {
  margin-bottom: 4px;
  font-size: 13px;
}
.unavailable-channel {
  margin-right: 8px;
  color: var(--el-text-color-regular);
}
</style>
