<script setup lang="ts">
import type { FormInstance, FormRules } from 'element-plus'
import { ElMessage } from 'element-plus'
import { reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import ThemeToggle from '@/components/ThemeToggle.vue'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const router = useRouter()
const route = useRoute()

const formRef = ref<FormInstance>()
const form = reactive({ username: '', password: '' })
const loading = ref(false)
const rules: FormRules = {
  username: [{ required: true, message: '请输入用户名', trigger: 'blur' }],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }],
}

async function submit() {
  if (!(await formRef.value?.validate().catch(() => false))) return
  loading.value = true
  try {
    await auth.login(form.username, form.password)
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : '/'
    await router.push(redirect)
  } catch (e) {
    ElMessage.error((e as Error).message)
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="page">
    <ThemeToggle class="login-theme" />
    <el-card
      class="card"
      shadow="hover"
    >
      <template #header>
        <div class="head">
          <div class="name">
            海外仓尾程网关
          </div>
          <div class="sub">
            管理后台 · 演示环境
          </div>
        </div>
      </template>
      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-position="top"
        @submit.prevent="submit"
      >
        <el-form-item
          label="用户名"
          prop="username"
        >
          <el-input
            v-model="form.username"
            autocomplete="username"
            placeholder="viewer / operator"
          />
        </el-form-item>
        <el-form-item
          label="密码"
          prop="password"
        >
          <el-input
            v-model="form.password"
            type="password"
            autocomplete="current-password"
            show-password
          />
        </el-form-item>
        <el-button
          type="primary"
          native-type="submit"
          :loading="loading"
          class="submit"
        >
          登录
        </el-button>
      </el-form>
      <div class="hint">
        <p class="hint-title">
          演示账号（密码均为 demo）
        </p>
        <ul>
          <li>
            <code>viewer / demo</code>：只读，可查看订单、轨迹和异常看板，不能出单、导入或处理告警
          </li>
          <li>
            <code>operator / demo</code>：操作员，可出单、导入订单、确认改用、人工核实和标记告警已解决
          </li>
        </ul>
      </div>
    </el-card>
  </div>
</template>

<style scoped>
.page {
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
}
.login-theme {
  position: absolute;
  top: 16px;
  right: 16px;
}
.card {
  width: 380px;
}
.name {
  font-size: 18px;
  font-weight: 600;
}
.sub {
  margin-top: 4px;
  color: var(--el-text-color-secondary);
  font-size: 13px;
}
.submit {
  width: 100%;
}
.hint {
  margin: 16px 0 0;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.hint-title {
  margin: 0 0 6px;
  font-weight: 600;
}
.hint ul {
  margin: 0;
  padding-left: 18px;
}
.hint li {
  margin-bottom: 4px;
  line-height: 1.5;
}
</style>
