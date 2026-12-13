<script setup lang="ts">
import { ElMessage, ElMessageBox } from 'element-plus'
import type { FormInstance, FormItemRule, FormRules } from 'element-plus'
import { onMounted, reactive, ref } from 'vue'

import { api, errorMessage } from '@/api/client'
import type { components } from '@/api/schema'
import { useMerchantStore } from '@/stores/merchant'
import {
  ROLE_LABELS,
  roleLabel,
  type AdminRole,
  type TagType,
} from '@/utils/labels'

type MerchantOut = components['schemas']['MerchantOut']
type UserOut = components['schemas']['UserOut']

const ROLE_VALUES: AdminRole[] = ['viewer', 'operator', 'admin']

const merchantStore = useMerchantStore()

const activeTab = ref('merchants')

const merchants = ref<MerchantOut[]>([])
const merchantsLoading = ref(false)
const merchantsError = ref('')

const users = ref<UserOut[]>([])
const usersLoading = ref(false)
const usersError = ref('')

const merchantDialog = ref(false)
const merchantFormRef = ref<FormInstance>()
const merchantForm = reactive({ code: '', name: '' })
const merchantSaving = ref(false)
const merchantError = ref('')

const userDialog = ref(false)
const userFormRef = ref<FormInstance>()
const userForm = reactive<{ username: string; password: string; role: AdminRole }>({
  username: '',
  password: '',
  role: 'operator',
})
const userSaving = ref(false)
const userError = ref('')

const roleDialog = ref(false)
const roleTarget = ref<UserOut | null>(null)
const roleValue = ref<AdminRole>('viewer')
const roleSaving = ref(false)
const roleError = ref('')

const apiKeyVisible = ref(false)
const apiKeyTitle = ref('')
const apiKeyCode = ref('')
const apiKeyValue = ref('')

const roleRequired: FormItemRule = {
  validator: (_rule, value, callback) => {
    if (ROLE_VALUES.includes(value as AdminRole)) {
      callback()
      return
    }
    callback(new Error('请选择角色'))
  },
  trigger: 'change',
}

const merchantRules: FormRules = {
  code: [
    { required: true, message: '请输入商户代码', trigger: 'blur' },
    {
      pattern: /^[A-Z0-9_]{2,32}$/,
      message: '商户代码只能包含大写字母、数字和下划线，长度 2–32 位',
      trigger: 'blur',
    },
  ],
  name: [{ required: true, message: '请输入商户名称', trigger: 'blur' }],
}

const userRules: FormRules = {
  username: [{ required: true, message: '请输入用户名', trigger: 'blur' }],
  password: [
    { required: true, message: '请输入密码', trigger: 'blur' },
    { min: 8, message: '密码至少 8 位', trigger: 'blur' },
  ],
  role: [roleRequired],
}

function formatDateTime(value: string | null | undefined): string {
  if (!value) {
    return '—'
  }
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', { hour12: false })
}

function roleTagType(role: AdminRole): TagType {
  if (role === 'admin') {
    return 'danger'
  }
  if (role === 'operator') {
    return 'warning'
  }
  return 'info'
}

async function loadMerchants(): Promise<void> {
  merchantsLoading.value = true
  merchantsError.value = ''
  try {
    const { data, error } = await api.GET('/merchants')
    if (error) {
      merchantsError.value = errorMessage(error)
      return
    }
    merchants.value = data ?? []
  } catch (error) {
    merchantsError.value = errorMessage(error)
  } finally {
    merchantsLoading.value = false
  }
}

async function loadUsers(): Promise<void> {
  usersLoading.value = true
  usersError.value = ''
  try {
    const { data, error } = await api.GET('/users')
    if (error) {
      usersError.value = errorMessage(error)
      return
    }
    users.value = data ?? []
  } catch (error) {
    usersError.value = errorMessage(error)
  } finally {
    usersLoading.value = false
  }
}

function showApiKey(title: string, code: string, value: string): void {
  apiKeyTitle.value = title
  apiKeyCode.value = code
  apiKeyValue.value = value
  apiKeyVisible.value = true
}

function openMerchantDialog(): void {
  merchantForm.code = ''
  merchantForm.name = ''
  merchantError.value = ''
  merchantDialog.value = true
}

async function createMerchant(): Promise<void> {
  merchantForm.code = merchantForm.code.trim().toUpperCase()
  merchantForm.name = merchantForm.name.trim()
  const valid = await merchantFormRef.value?.validate().catch(() => false)
  if (!valid) {
    return
  }
  merchantSaving.value = true
  merchantError.value = ''
  try {
    const { data, error } = await api.POST('/merchants', {
      body: { code: merchantForm.code, name: merchantForm.name },
    })
    if (error) {
      merchantError.value = errorMessage(error)
      return
    }
    if (!data) {
      return
    }
    merchantDialog.value = false
    showApiKey(`商户 ${data.code} 已创建`, data.code, data.api_key)
    await loadMerchants()
    await merchantStore.loadMerchants(true)
  } catch (error) {
    merchantError.value = errorMessage(error)
  } finally {
    merchantSaving.value = false
  }
}

async function rotateKey(merchant: MerchantOut): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `轮换后 ${merchant.code} 的旧 API Key 会立即失效。`,
      '轮换 API Key',
      {
        type: 'warning',
        confirmButtonText: '确认轮换',
        cancelButtonText: '取消',
      },
    )
  } catch {
    return
  }
  try {
    const { data, error } = await api.POST('/merchants/{code}/rotate-key', {
      params: { path: { code: merchant.code } },
    })
    if (error) {
      ElMessage.error(errorMessage(error))
      return
    }
    if (!data) {
      return
    }
    showApiKey(`商户 ${merchant.code} 的新 API Key`, merchant.code, data.api_key)
  } catch (error) {
    ElMessage.error(errorMessage(error))
  }
}

function openUserDialog(): void {
  userForm.username = ''
  userForm.password = ''
  userForm.role = 'operator'
  userError.value = ''
  userDialog.value = true
}

async function createUser(): Promise<void> {
  userForm.username = userForm.username.trim()
  const valid = await userFormRef.value?.validate().catch(() => false)
  if (!valid) {
    return
  }
  userSaving.value = true
  userError.value = ''
  try {
    const { data, error } = await api.POST('/users', {
      body: {
        username: userForm.username,
        password: userForm.password,
        role: userForm.role,
      },
    })
    if (error) {
      userError.value = errorMessage(error)
      return
    }
    if (!data) {
      return
    }
    ElMessage.success('用户已创建')
    userDialog.value = false
    await loadUsers()
  } catch (error) {
    userError.value = errorMessage(error)
  } finally {
    userSaving.value = false
  }
}

function openRoleDialog(user: UserOut): void {
  roleTarget.value = user
  roleValue.value = user.role
  roleError.value = ''
  roleDialog.value = true
}

async function saveRole(): Promise<void> {
  const target = roleTarget.value
  if (target === null) {
    return
  }
  roleSaving.value = true
  roleError.value = ''
  try {
    const { data, error } = await api.PATCH('/users/{user_id}', {
      params: { path: { user_id: target.id } },
      body: { role: roleValue.value },
    })
    if (error) {
      roleError.value = errorMessage(error)
      return
    }
    if (!data) {
      return
    }
    ElMessage.success('角色已更新')
    roleDialog.value = false
    await loadUsers()
  } catch (error) {
    roleError.value = errorMessage(error)
  } finally {
    roleSaving.value = false
  }
}

async function resetPassword(user: UserOut): Promise<void> {
  let password = ''
  try {
    const { value } = await ElMessageBox.prompt(
      `为 ${user.username} 设置新密码（至少 8 位）。`,
      '重置密码',
      {
        confirmButtonText: '重置',
        cancelButtonText: '取消',
        inputType: 'password',
        inputValidator: (value: string) =>
          value.trim().length >= 8 ? true : '密码至少 8 位',
      },
    )
    password = value
  } catch {
    return
  }
  try {
    const { error } = await api.PATCH('/users/{user_id}', {
      params: { path: { user_id: user.id } },
      body: { password },
    })
    if (error) {
      ElMessage.error(errorMessage(error))
      return
    }
    ElMessage.success('密码已重置')
  } catch (error) {
    ElMessage.error(errorMessage(error))
  }
}

async function copyApiKey(): Promise<void> {
  const text = apiKeyValue.value
  try {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      await navigator.clipboard.writeText(text)
    } else {
      fallbackCopy(text)
    }
    ElMessage.success('已复制')
  } catch {
    try {
      fallbackCopy(text)
      ElMessage.success('已复制')
    } catch {
      ElMessage.error('复制失败，请手动选择并复制')
    }
  }
}

function fallbackCopy(text: string): void {
  const textarea = document.createElement('textarea')
  textarea.value = text
  textarea.style.position = 'fixed'
  textarea.style.opacity = '0'
  document.body.appendChild(textarea)
  textarea.select()
  const copied = document.execCommand('copy')
  textarea.remove()
  if (!copied) {
    throw new Error('copy failed')
  }
}

onMounted(() => {
  void loadMerchants()
  void loadUsers()
})
</script>

<template>
  <div class="admin">
    <el-card>
      <el-tabs v-model="activeTab">
        <el-tab-pane
          label="商户"
          name="merchants"
        >
          <div class="toolbar">
            <el-button
              type="primary"
              @click="openMerchantDialog"
            >
              新建商户
            </el-button>
            <el-button
              plain
              :loading="merchantsLoading"
              @click="loadMerchants"
            >
              刷新
            </el-button>
          </div>

          <el-alert
            v-if="merchantsError"
            :title="merchantsError"
            type="error"
            :closable="false"
            show-icon
            class="table-error"
          />

          <el-table
            v-loading="merchantsLoading"
            :data="merchants"
            border
            stripe
          >
            <el-table-column
              prop="id"
              label="ID"
              width="80"
            />
            <el-table-column
              prop="code"
              label="商户代码"
              min-width="140"
            />
            <el-table-column
              prop="name"
              label="商户名称"
              min-width="180"
            />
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
              width="150"
              fixed="right"
            >
              <template #default="{ row }">
                <el-button
                  link
                  type="warning"
                  @click="rotateKey(row)"
                >
                  轮换 Key
                </el-button>
              </template>
            </el-table-column>
            <template #empty>
              <el-empty description="暂无商户" />
            </template>
          </el-table>
        </el-tab-pane>

        <el-tab-pane
          label="用户"
          name="users"
        >
          <div class="toolbar">
            <el-button
              type="primary"
              @click="openUserDialog"
            >
              新建用户
            </el-button>
            <el-button
              plain
              :loading="usersLoading"
              @click="loadUsers"
            >
              刷新
            </el-button>
          </div>

          <el-alert
            v-if="usersError"
            :title="usersError"
            type="error"
            :closable="false"
            show-icon
            class="table-error"
          />

          <el-table
            v-loading="usersLoading"
            :data="users"
            border
            stripe
          >
            <el-table-column
              prop="id"
              label="ID"
              width="80"
            />
            <el-table-column
              prop="username"
              label="用户名"
              min-width="150"
            />
            <el-table-column
              label="角色"
              width="120"
            >
              <template #default="{ row }">
                <el-tag
                  :type="roleTagType(row.role)"
                  size="small"
                >
                  {{ roleLabel(row.role) }}
                </el-tag>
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
              width="190"
              fixed="right"
            >
              <template #default="{ row }">
                <el-button
                  link
                  type="primary"
                  @click="openRoleDialog(row)"
                >
                  改角色
                </el-button>
                <el-button
                  link
                  type="warning"
                  @click="resetPassword(row)"
                >
                  重置密码
                </el-button>
              </template>
            </el-table-column>
            <template #empty>
              <el-empty description="暂无用户" />
            </template>
          </el-table>
        </el-tab-pane>
      </el-tabs>
    </el-card>

    <el-dialog
      v-model="merchantDialog"
      title="新建商户"
      width="480px"
      :close-on-click-modal="false"
    >
      <el-form
        ref="merchantFormRef"
        :model="merchantForm"
        :rules="merchantRules"
        label-width="90px"
      >
        <el-form-item
          label="商户代码"
          prop="code"
        >
          <el-input
            v-model="merchantForm.code"
            maxlength="32"
            placeholder="例如 ACME_STORE"
          />
        </el-form-item>
        <el-form-item
          label="商户名称"
          prop="name"
        >
          <el-input
            v-model="merchantForm.name"
            maxlength="200"
          />
        </el-form-item>
      </el-form>
      <el-alert
        v-if="merchantError"
        :title="merchantError"
        type="error"
        :closable="false"
        show-icon
      />
      <template #footer>
        <el-button @click="merchantDialog = false">
          取消
        </el-button>
        <el-button
          type="primary"
          :loading="merchantSaving"
          @click="createMerchant"
        >
          创建
        </el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="userDialog"
      title="新建用户"
      width="480px"
      :close-on-click-modal="false"
    >
      <el-form
        ref="userFormRef"
        :model="userForm"
        :rules="userRules"
        label-width="90px"
      >
        <el-form-item
          label="用户名"
          prop="username"
        >
          <el-input
            v-model="userForm.username"
            maxlength="64"
            autocomplete="off"
          />
        </el-form-item>
        <el-form-item
          label="密码"
          prop="password"
        >
          <el-input
            v-model="userForm.password"
            type="password"
            show-password
            autocomplete="new-password"
          />
        </el-form-item>
        <el-form-item
          label="角色"
          prop="role"
        >
          <el-select
            v-model="userForm.role"
            style="width: 100%"
          >
            <el-option
              v-for="item in ROLE_VALUES"
              :key="item"
              :label="ROLE_LABELS[item]"
              :value="item"
            />
          </el-select>
        </el-form-item>
      </el-form>
      <el-alert
        v-if="userError"
        :title="userError"
        type="error"
        :closable="false"
        show-icon
      />
      <template #footer>
        <el-button @click="userDialog = false">
          取消
        </el-button>
        <el-button
          type="primary"
          :loading="userSaving"
          @click="createUser"
        >
          创建
        </el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="roleDialog"
      :title="`修改角色：${roleTarget?.username ?? ''}`"
      width="420px"
      :close-on-click-modal="false"
    >
      <el-form label-width="60px">
        <el-form-item label="角色">
          <el-select
            v-model="roleValue"
            style="width: 100%"
          >
            <el-option
              v-for="item in ROLE_VALUES"
              :key="item"
              :label="ROLE_LABELS[item]"
              :value="item"
            />
          </el-select>
        </el-form-item>
      </el-form>
      <el-alert
        v-if="roleError"
        :title="roleError"
        type="error"
        :closable="false"
        show-icon
      />
      <template #footer>
        <el-button @click="roleDialog = false">
          取消
        </el-button>
        <el-button
          type="primary"
          :loading="roleSaving"
          @click="saveRole"
        >
          保存
        </el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="apiKeyVisible"
      :title="apiKeyTitle"
      width="560px"
      :close-on-click-modal="false"
    >
      <el-alert
        title="API Key 只显示一次，请立即保存"
        type="warning"
        :closable="false"
        show-icon
      />
      <div class="key-box">
        <code>{{ apiKeyValue }}</code>
      </div>
      <p class="muted">
        商户：{{ apiKeyCode }}
      </p>
      <template #footer>
        <el-button @click="copyApiKey">
          复制
        </el-button>
        <el-button
          type="primary"
          @click="apiKeyVisible = false"
        >
          我已保存
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.admin {
  min-height: 200px;
}
.toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}
.table-error {
  margin-bottom: 12px;
}
.key-box {
  margin: 16px 0;
  padding: 12px;
  background: var(--el-fill-color-light);
  border-radius: 4px;
  word-break: break-all;
}
.key-box code {
  font-size: 13px;
}
.muted {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
</style>
