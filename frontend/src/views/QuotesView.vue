<script setup lang="ts">
import type { FormInstance, FormItemRule, FormRules } from 'element-plus'
import { computed, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { api, errorMessage } from '@/api/client'
import type { components } from '@/api/schema'
import AppIcon from '@/components/AppIcon.vue'
import CarrierBadge from '@/components/CarrierBadge.vue'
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
    <aside class="panel params">
      <header class="panel__head">
        <span>包裹参数</span>
        <span
          v-if="orderRef"
          class="muted"
        >订单 {{ orderRef }}</span>
      </header>
      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-position="top"
        class="panel__body params__form"
        @submit.prevent="compare"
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

        <div class="dims">
          <el-form-item
            label="长 (cm)"
            prop="lengthCm"
          >
            <el-input
              v-model="form.lengthCm"
              placeholder="可选"
            />
          </el-form-item>
          <el-form-item
            label="宽 (cm)"
            prop="widthCm"
          >
            <el-input
              v-model="form.widthCm"
              placeholder="可选"
            />
          </el-form-item>
          <el-form-item
            label="高 (cm)"
            prop="heightCm"
          >
            <el-input
              v-model="form.heightCm"
              placeholder="可选"
            />
          </el-form-item>
        </div>

        <div class="pair">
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
        </div>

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

        <el-button
          type="primary"
          class="params__submit"
          :loading="quoteLoading"
          native-type="submit"
        >
          比价
        </el-button>
      </el-form>
    </aside>

    <section class="results">
      <el-alert
        v-if="quoteError"
        :title="quoteError"
        type="error"
        :closable="false"
        show-icon
      />

      <div
        v-if="!quote"
        class="panel empty-guide"
      >
        <span class="empty-guide__icon">
          <AppIcon
            name="scale"
            :size="26"
          />
        </span>
        <h3>填写包裹参数后点击「比价」</h3>
        <p class="muted">
          至少需要重量和目的地邮编；填写长宽高会按体积重计费，结果按价格从低到高列出，可直接出单。
        </p>
      </div>

      <template v-else>
        <div class="panel">
          <header class="panel__head">
            <span class="zone-line">
              比价结果
              <el-tag
                :type="quote.zone === 'unsupported' ? 'danger' : 'info'"
                size="small"
              >
                {{ zoneLabel(quote.zone) }}
              </el-tag>
            </span>
            <span class="muted num">报价日期 {{ quote.quote_date }} · {{ quote.available.length }} 个可用</span>
          </header>

          <el-table
            v-if="quote.available.length > 0"
            :data="quote.available"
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
                        <span class="num">{{ formatEur(scope.row.amount) }}</span>
                      </template>
                    </el-table-column>
                  </el-table>
                </div>
              </template>
            </el-table-column>
            <el-table-column
              label="渠道 / 服务"
              min-width="220"
            >
              <template #default="{ row }">
                <div class="service-cell">
                  <CarrierBadge :carrier="row.carrier" />
                  <span class="service-name">{{ row.service_name }}</span>
                </div>
              </template>
            </el-table-column>
            <el-table-column
              label="派送"
              width="96"
            >
              <template #default="{ row }">
                <el-tag
                  :type="row.delivery_mode === 'pickup' ? 'warning' : 'success'"
                  size="small"
                >
                  {{ deliveryLabel(row.delivery_mode) }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column
              label="价格 €"
              width="150"
              align="right"
            >
              <template #default="{ row }">
                <div class="price-cell">
                  <el-tag
                    v-if="isCheapest(row.price_eur)"
                    type="success"
                    size="small"
                  >
                    最低价
                  </el-tag>
                  <span
                    class="price num"
                    :class="{ 'is-best': isCheapest(row.price_eur) }"
                  >{{ formatEur(row.price_eur) }}</span>
                </div>
              </template>
            </el-table-column>
            <el-table-column
              label="时效（天）"
              width="96"
              align="center"
            >
              <template #default="{ row }">
                <span class="num">{{ row.transit_days ?? '—' }}</span>
              </template>
            </el-table-column>
            <el-table-column
              label="计费重 kg"
              width="100"
              align="right"
            >
              <template #default="{ row }">
                <span class="num">{{ row.chargeable_weight_kg }}</span>
              </template>
            </el-table-column>
            <el-table-column
              label="操作"
              width="96"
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
                      :plain="!isCheapest(row.price_eur)"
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
            description="没有可用报价，看看下方不可用原因或调整参数"
          />
        </div>

        <div
          v-if="quote.unavailable.length > 0"
          class="panel"
        >
          <header class="panel__head">
            <span>不可用渠道</span>
            <span class="muted num">{{ quote.unavailable.length }} 个</span>
          </header>
          <ul class="unavailable">
            <li
              v-for="item in quote.unavailable"
              :key="`${item.carrier}/${item.service}`"
            >
              <CarrierBadge :carrier="item.carrier" />
              <span class="unavailable-channel">{{ item.service_name }}</span>
              <span class="unavailable-reason">{{ item.reason }}<span class="mono">（{{ item.reason_code }}）</span></span>
            </li>
          </ul>
        </div>
      </template>
    </section>

    <CreateShipmentDialog
      v-model="dialogVisible"
      :quote="selectedQuote"
      :order-ref="orderRef"
    />
  </div>
</template>

<style scoped>
.quotes {
  display: grid;
  grid-template-columns: 360px minmax(0, 1fr);
  gap: var(--app-gap);
  align-items: start;
}
.params {
  position: sticky;
  top: 0;
}
.params__form :deep(.el-form-item) {
  margin-bottom: 14px;
}
.params__form :deep(.el-form-item__label) {
  margin-bottom: 4px;
  line-height: 20px;
  font-size: 13px;
  color: var(--app-text-secondary);
}
.params__form :deep(.el-select),
.params__form :deep(.el-date-editor) {
  width: 100%;
}
.dims {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}
.pair {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
.params__submit {
  width: 100%;
  margin-top: 4px;
}
.results {
  display: flex;
  flex-direction: column;
  gap: var(--app-gap);
  min-width: 0;
}
.empty-guide {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 56px 24px;
  text-align: center;
}
.empty-guide__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 52px;
  height: 52px;
  border-radius: 14px;
  color: var(--app-brand);
  background: var(--app-brand-soft);
}
.empty-guide h3 {
  margin: 16px 0 6px;
  font-size: 15px;
  font-weight: 600;
}
.empty-guide p {
  max-width: 420px;
  margin: 0;
  line-height: 1.6;
}
.zone-line {
  display: inline-flex;
  align-items: center;
  gap: 10px;
}
.service-cell {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.service-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.price-cell {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
}
.price {
  font-weight: 600;
}
.price.is-best {
  color: var(--app-success);
}
.breakdown {
  padding: 8px 24px 8px 48px;
}
.unavailable {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin: 0;
  padding: 14px 18px;
  list-style: none;
  font-size: 13px;
}
.unavailable li {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.unavailable-channel {
  color: var(--app-text-primary);
}
.unavailable-reason {
  color: var(--app-text-secondary);
}

/* Narrow screens: parameters become a compact three-column bar above the results. */
@media (width <= 1200px) {
  .quotes {
    grid-template-columns: minmax(0, 1fr);
  }
  .params {
    position: static;
  }
  .params__form {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 2fr) minmax(0, 1fr);
    column-gap: 12px;
    align-items: end;
  }
  .params__submit {
    margin: 0 0 14px;
  }
}

@media (width <= 760px) {
  .params__form {
    display: block;
  }
}
</style>
