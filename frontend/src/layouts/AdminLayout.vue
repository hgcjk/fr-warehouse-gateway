<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import HealthBadge from '@/components/HealthBadge.vue'
import { useAuthStore } from '@/stores/auth'
import { useMerchantStore } from '@/stores/merchant'
import { roleLabel } from '@/utils/labels'

const auth = useAuthStore()
const merchant = useMerchantStore()
const route = useRoute()
const router = useRouter()

const menu = computed(() => {
  const items = [
    { path: '/', label: '概览' },
    { path: '/quotes', label: '比价' },
    { path: '/orders', label: '订单' },
    { path: '/tariffs', label: '价目表' },
    { path: '/alerts', label: '异常看板' },
  ]
  if (auth.isAdmin) {
    items.push({ path: '/admin', label: '管理' })
  }
  return items
})

const roleText = computed(() => roleLabel(auth.user?.role))

function onMerchantChange(code: string) {
  merchant.setMerchant(code)
}

function logout() {
  auth.logout()
  router.push({ name: 'login' })
}

onMounted(() => {
  void merchant.loadMerchants()
})
</script>

<template>
  <el-container class="layout">
    <el-aside
      width="200px"
      class="aside"
    >
      <div class="brand">
        海外仓尾程网关
      </div>
      <el-menu
        :default-active="route.path"
        router
      >
        <el-menu-item
          v-for="item in menu"
          :key="item.path"
          :index="item.path"
        >
          {{ item.label }}
        </el-menu-item>
      </el-menu>
    </el-aside>
    <el-container>
      <el-header class="header">
        <span class="title">{{ route.meta.title }}</span>
        <div class="right">
          <el-select
            v-if="merchant.merchants.length > 0"
            :model-value="merchant.currentCode"
            size="small"
            class="merchant-select"
            placeholder="选择商户"
            @change="onMerchantChange"
          >
            <el-option
              v-for="item in merchant.merchants"
              :key="item.code"
              :label="`${item.code} · ${item.name}`"
              :value="item.code"
            />
          </el-select>
          <HealthBadge />
          <el-tag
            :type="auth.canOperate ? 'warning' : 'info'"
            effect="plain"
          >
            {{ roleText }}
          </el-tag>
          <span>{{ auth.user?.username }}</span>
          <el-button
            link
            type="primary"
            @click="logout"
          >
            退出
          </el-button>
        </div>
      </el-header>
      <el-main>
        <RouterView />
      </el-main>
    </el-container>
  </el-container>
</template>

<style scoped>
.layout {
  height: 100%;
}
.aside {
  background: var(--el-bg-color);
  border-right: 1px solid var(--el-border-color-light);
}
.aside .el-menu {
  border-right: none;
}
.brand {
  height: 60px;
  line-height: 60px;
  padding: 0 20px;
  font-weight: 600;
  border-bottom: 1px solid var(--el-border-color-light);
}
.header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  background: var(--el-bg-color);
  border-bottom: 1px solid var(--el-border-color-light);
}
.title {
  font-size: 16px;
  font-weight: 600;
}
.right {
  display: flex;
  align-items: center;
  gap: 12px;
}
.merchant-select {
  width: 190px;
}
</style>
