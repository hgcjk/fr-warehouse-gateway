<script setup lang="ts">
import { ElMessage } from 'element-plus'
import type { FormInstance, FormItemRule, FormRules } from 'element-plus'
import { computed, reactive, ref, watch } from 'vue'

import { api, errorMessage } from '@/api/client'
import type { components } from '@/api/schema'

type OrderOut = components['schemas']['OrderOut']
type OrderUpdate = components['schemas']['OrderUpdate']

const props = defineProps<{
  modelValue: boolean
  order: OrderOut | null
}>()

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  saved: []
}>()

interface EditForm {
  recipientName: string
  addressLine: string
  city: string
  postcode: string
  weightKg: string
  lengthCm: string
  widthCm: string
  heightCm: string
}

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value),
})

const formRef = ref<FormInstance>()
const form = reactive<EditForm>({
  recipientName: '',
  addressLine: '',
  city: '',
  postcode: '',
  weightKg: '',
  lengthCm: '',
  widthCm: '',
  heightCm: '',
})
const saving = ref(false)
const submitError = ref('')

const postcodeRule: FormItemRule = {
  validator: (_rule, value, callback) => {
    const text = String(value ?? '').trim()
    if (!/^\d{5}$/.test(text)) {
      callback(new Error('邮编必须是 5 位数字'))
      return
    }
    callback()
  },
  trigger: 'blur',
}

const weightRule: FormItemRule = {
  validator: (_rule, value, callback) => {
    const text = String(value ?? '').trim()
    const parsed = Number(text)
    if (text === '' || !Number.isFinite(parsed) || parsed <= 0 || parsed > 1000) {
      callback(new Error('重量必须大于 0 且不超过 1000 kg'))
      return
    }
    callback()
  },
  trigger: 'blur',
}

const dimensionRule: FormItemRule = {
  validator: (_rule, value, callback) => {
    const text = String(value ?? '').trim()
    if (text === '') {
      callback()
      return
    }
    const parsed = Number(text)
    if (!Number.isFinite(parsed) || parsed <= 0) {
      callback(new Error('尺寸必须大于 0'))
      return
    }
    callback()
  },
  trigger: 'blur',
}

const rules: FormRules<EditForm> = {
  recipientName: [{ required: true, message: '请输入收件人', trigger: 'blur' }],
  addressLine: [{ required: true, message: '请输入地址', trigger: 'blur' }],
  city: [{ required: true, message: '请输入城市', trigger: 'blur' }],
  postcode: [
    { required: true, message: '请输入邮编', trigger: 'blur' },
    postcodeRule,
  ],
  weightKg: [
    { required: true, message: '请输入重量', trigger: 'blur' },
    weightRule,
  ],
  lengthCm: [dimensionRule],
  widthCm: [dimensionRule],
  heightCm: [dimensionRule],
}

function fillForm(order: OrderOut | null): void {
  submitError.value = ''
  if (order === null) {
    return
  }
  form.recipientName = order.recipient_name
  form.addressLine = order.address_line
  form.city = order.city
  form.postcode = order.postcode
  form.weightKg = order.weight_kg
  form.lengthCm = order.length_cm ?? ''
  form.widthCm = order.width_cm ?? ''
  form.heightCm = order.height_cm ?? ''
}

function dimensionOrNull(value: string): string | null {
  const text = value.trim()
  return text === '' ? null : text
}

async function submit(): Promise<void> {
  const order = props.order
  if (!formRef.value || order === null) {
    return
  }
  try {
    await formRef.value.validate()
  } catch {
    return
  }

  saving.value = true
  submitError.value = ''
  try {
    const body: OrderUpdate = {
      recipient_name: form.recipientName.trim(),
      address_line: form.addressLine.trim(),
      city: form.city.trim(),
      postcode: form.postcode.trim(),
      weight_kg: form.weightKg.trim(),
      length_cm: dimensionOrNull(form.lengthCm),
      width_cm: dimensionOrNull(form.widthCm),
      height_cm: dimensionOrNull(form.heightCm),
    }
    const { data, error } = await api.PATCH('/orders/{order_id}', {
      params: { path: { order_id: order.id } },
      body,
    })
    if (error) {
      submitError.value = errorMessage(error)
      return
    }
    if (!data) {
      return
    }
    ElMessage.success('订单已更新')
    visible.value = false
    emit('saved')
  } catch (error) {
    submitError.value = errorMessage(error)
  } finally {
    saving.value = false
  }
}

watch(
  () => [props.modelValue, props.order] as const,
  ([open]) => {
    if (open) {
      fillForm(props.order)
    }
  },
  { immediate: true },
)
</script>

<template>
  <el-dialog
    v-model="visible"
    :title="`编辑订单 ${order?.order_ref ?? ''}`"
    width="620px"
    :close-on-click-modal="false"
  >
    <el-form
      ref="formRef"
      :model="form"
      :rules="rules"
      label-width="90px"
    >
      <el-row :gutter="16">
        <el-col
          :xs="24"
          :sm="12"
        >
          <el-form-item
            label="收件人"
            prop="recipientName"
          >
            <el-input
              v-model="form.recipientName"
              maxlength="200"
            />
          </el-form-item>
        </el-col>
        <el-col
          :xs="24"
          :sm="12"
        >
          <el-form-item
            label="城市"
            prop="city"
          >
            <el-input
              v-model="form.city"
              maxlength="100"
            />
          </el-form-item>
        </el-col>
        <el-col :span="24">
          <el-form-item
            label="地址"
            prop="addressLine"
          >
            <el-input
              v-model="form.addressLine"
              maxlength="300"
            />
          </el-form-item>
        </el-col>
        <el-col
          :xs="24"
          :sm="12"
        >
          <el-form-item
            label="邮编"
            prop="postcode"
          >
            <el-input
              v-model="form.postcode"
              maxlength="5"
              placeholder="5 位数字"
            />
          </el-form-item>
        </el-col>
        <el-col
          :xs="24"
          :sm="12"
        >
          <el-form-item
            label="重量 kg"
            prop="weightKg"
          >
            <el-input
              v-model="form.weightKg"
              placeholder="大于 0"
            />
          </el-form-item>
        </el-col>
        <el-col
          :xs="24"
          :sm="8"
        >
          <el-form-item
            label="长 cm"
            prop="lengthCm"
          >
            <el-input
              v-model="form.lengthCm"
              placeholder="可选"
            />
          </el-form-item>
        </el-col>
        <el-col
          :xs="24"
          :sm="8"
        >
          <el-form-item
            label="宽 cm"
            prop="widthCm"
          >
            <el-input
              v-model="form.widthCm"
              placeholder="可选"
            />
          </el-form-item>
        </el-col>
        <el-col
          :xs="24"
          :sm="8"
        >
          <el-form-item
            label="高 cm"
            prop="heightCm"
          >
            <el-input
              v-model="form.heightCm"
              placeholder="可选"
            />
          </el-form-item>
        </el-col>
      </el-row>
    </el-form>

    <el-alert
      v-if="submitError"
      :title="submitError"
      type="error"
      :closable="false"
      show-icon
    />
    <p class="hint">
      只有未出单或运单失败的订单可以修改；尺寸留空表示清除。
    </p>

    <template #footer>
      <el-button @click="visible = false">
        取消
      </el-button>
      <el-button
        type="primary"
        :loading="saving"
        @click="submit"
      >
        保存
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.hint {
  margin: 8px 0 0;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
</style>
