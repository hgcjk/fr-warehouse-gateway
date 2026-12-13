<script setup lang="ts">
import type { UploadFile, UploadInstance } from 'element-plus'
import { ref } from 'vue'

import { api, errorMessage } from '@/api/client'
import type { components } from '@/api/schema'
import { MERCHANT_CODE } from '@/config'
import { useAuthStore } from '@/stores/auth'

type ImportCsvBody = components['schemas']['Body_import_orders_csv_orders_import_csv_post']
type OrderImportResult = components['schemas']['OrderImportResult']

const emit = defineEmits<{
  imported: []
}>()

const auth = useAuthStore()
const uploadRef = ref<UploadInstance>()
const importing = ref(false)
const result = ref<OrderImportResult | null>(null)
const importError = ref('')
const dialogVisible = ref(false)

async function handleFileChange(uploadFile: UploadFile): Promise<void> {
  const raw = uploadFile.raw
  if (!raw || importing.value) {
    return
  }

  importing.value = true
  importError.value = ''
  result.value = null
  try {
    const formData = new FormData()
    formData.append('merchant_code', MERCHANT_CODE)
    formData.append('file', raw)

    const { data, error } = await api.POST('/orders/import.csv', {
      body: formData as unknown as ImportCsvBody,
    })
    if (error) {
      importError.value = errorMessage(error)
      dialogVisible.value = true
      return
    }
    result.value = data ?? null
    dialogVisible.value = true
    if (data && data.created > 0) {
      emit('imported')
    }
  } catch (error) {
    importError.value = errorMessage(error)
    dialogVisible.value = true
  } finally {
    importing.value = false
    uploadRef.value?.clearFiles()
  }
}
</script>

<template>
  <el-tooltip
    :disabled="auth.canOperate"
    content="只读账号不能导入订单"
    placement="top"
  >
    <span>
      <el-upload
        ref="uploadRef"
        :auto-upload="false"
        :show-file-list="false"
        :disabled="!auth.canOperate || importing"
        accept=".csv,text/csv"
        :on-change="handleFileChange"
      >
        <el-button
          type="primary"
          :loading="importing"
          :disabled="!auth.canOperate"
        >
          导入 CSV
        </el-button>
      </el-upload>
    </span>
  </el-tooltip>

  <el-dialog
    v-model="dialogVisible"
    title="导入结果"
    width="640px"
  >
    <el-alert
      v-if="importError"
      :title="importError"
      type="error"
      :closable="false"
      show-icon
    />

    <template v-else-if="result">
      <el-descriptions
        :column="3"
        size="small"
        border
      >
        <el-descriptions-item label="新增">
          {{ result.created }} 条
        </el-descriptions-item>
        <el-descriptions-item label="跳过">
          {{ result.skipped.length }} 条
        </el-descriptions-item>
        <el-descriptions-item label="错误">
          {{ result.errors.length }} 行
        </el-descriptions-item>
      </el-descriptions>

      <template v-if="result.skipped.length > 0">
        <h4 class="section-title">
          跳过的订单
        </h4>
        <el-table
          :data="result.skipped"
          size="small"
          border
        >
          <el-table-column
            label="订单号"
            min-width="160"
          >
            <template #default="{ row }">
              {{ row.order_ref ?? '—' }}
            </template>
          </el-table-column>
          <el-table-column
            prop="reason"
            label="原因"
            min-width="180"
          />
        </el-table>
      </template>

      <template v-if="result.errors.length > 0">
        <h4 class="section-title">
          错误行
        </h4>
        <el-table
          :data="result.errors"
          size="small"
          border
        >
          <el-table-column
            prop="row"
            label="行号"
            width="80"
          />
          <el-table-column
            label="订单号"
            min-width="140"
          >
            <template #default="{ row }">
              {{ row.order_ref ?? '—' }}
            </template>
          </el-table-column>
          <el-table-column
            prop="reason"
            label="原因"
            min-width="200"
          />
        </el-table>
      </template>
    </template>

    <template #footer>
      <el-button @click="dialogVisible = false">
        关闭
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.section-title {
  margin: 16px 0 8px;
  font-size: 14px;
  font-weight: 600;
}
</style>
