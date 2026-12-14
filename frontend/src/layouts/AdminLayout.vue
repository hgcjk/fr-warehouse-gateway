<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import AppIcon from '@/components/AppIcon.vue'
import type { IconName } from '@/components/icons'
import HealthBadge from '@/components/HealthBadge.vue'
import ThemeToggle from '@/components/ThemeToggle.vue'
import { useAuthStore } from '@/stores/auth'
import { useMerchantStore } from '@/stores/merchant'
import { roleLabel } from '@/utils/labels'

interface NavItem {
  path: string
  label: string
  icon: IconName
}

const auth = useAuthStore()
const merchant = useMerchantStore()
const route = useRoute()
const router = useRouter()

const menu = computed<NavItem[]>(() => {
  const items: NavItem[] = [
    { path: '/', label: '概览', icon: 'dashboard' },
    { path: '/quotes', label: '比价', icon: 'scale' },
    { path: '/orders', label: '订单', icon: 'package' },
    { path: '/tariffs', label: '价目表', icon: 'receipt' },
    { path: '/alerts', label: '异常看板', icon: 'alert' },
  ]
  if (auth.isAdmin) {
    items.push({ path: '/admin', label: '管理', icon: 'shield' })
  }
  return items
})

/** Shipment detail pages belong to the orders section. */
function isActive(path: string): boolean {
  if (path === '/') {
    return route.path === '/'
  }
  if (path === '/orders' && route.name === 'shipment-detail') {
    return true
  }
  return route.path === path || route.path.startsWith(`${path}/`)
}

const roleText = computed(() => roleLabel(auth.user?.role))
const username = computed(() => auth.user?.username ?? '')
const initial = computed(() => username.value.slice(0, 1).toUpperCase() || '?')

function onMerchantChange(code: string) {
  merchant.setMerchant(code)
}

function onUserCommand(command: string) {
  if (command === 'logout') {
    auth.logout()
    void router.push({ name: 'login' })
  }
}

onMounted(() => {
  void merchant.loadMerchants()
})
</script>

<template>
  <div class="shell">
    <aside class="nav">
      <div class="brand">
        <span class="brand__logo">
          <AppIcon
            name="truck"
            :size="18"
          />
        </span>
        <span class="brand__text">
          <span class="brand__name">海外仓尾程网关</span>
          <span class="brand__sub">Last-mile Gateway</span>
        </span>
      </div>
      <nav class="nav__list">
        <router-link
          v-for="item in menu"
          :key="item.path"
          :to="item.path"
          class="nav__item"
          :class="{ 'is-active': isActive(item.path) }"
          :title="item.label"
        >
          <AppIcon
            :name="item.icon"
            :size="18"
          />
          <span class="nav__label">{{ item.label }}</span>
        </router-link>
      </nav>
    </aside>

    <div class="body">
      <header class="topbar">
        <h1 class="topbar__title">
          {{ route.meta.title }}
        </h1>
        <div class="topbar__right">
          <el-select
            v-if="merchant.merchants.length > 0"
            :model-value="merchant.currentCode"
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
          <ThemeToggle />
          <el-dropdown
            trigger="click"
            placement="bottom-end"
            @command="onUserCommand"
          >
            <button
              type="button"
              class="user"
            >
              <span class="user__avatar">{{ initial }}</span>
              <span class="user__meta">
                <span class="user__name">{{ username }}</span>
                <span class="user__role">{{ roleText }}</span>
              </span>
              <AppIcon
                name="chevronDown"
                :size="14"
              />
            </button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item disabled>
                  {{ username }} · {{ roleText }}
                </el-dropdown-item>
                <el-dropdown-item
                  command="logout"
                  divided
                >
                  <span class="logout-item">
                    <AppIcon
                      name="logout"
                      :size="15"
                    />
                    退出登录
                  </span>
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </header>
      <main class="content">
        <RouterView />
      </main>
    </div>
  </div>
</template>

<style scoped>
.shell {
  display: flex;
  height: 100%;
  background: var(--app-bg-page);
}

/* ---------- Sidebar ---------- */
.nav {
  display: flex;
  flex-direction: column;
  flex-shrink: 0;
  width: 216px;
  background: var(--app-bg-nav);
  border-right: 1px solid var(--app-border);
}
.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  height: 60px;
  padding: 0 18px;
  border-bottom: 1px solid var(--app-border);
}
.brand__logo {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border-radius: 9px;
  color: #ffffff;
  background: linear-gradient(135deg, var(--app-brand), color-mix(in srgb, var(--app-brand) 60%, #7c3aed));
  flex-shrink: 0;
}
.brand__text {
  display: flex;
  flex-direction: column;
  line-height: 1.2;
  min-width: 0;
}
.brand__name {
  font-size: 14px;
  font-weight: 600;
  white-space: nowrap;
}
.brand__sub {
  font-size: 11px;
  color: var(--app-text-muted);
  letter-spacing: 0.02em;
}
.nav__list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 14px 12px;
}
.nav__item {
  position: relative;
  display: flex;
  align-items: center;
  gap: 12px;
  height: 40px;
  padding: 0 12px;
  border-radius: 999px;
  color: var(--app-text-secondary);
  font-size: 14px;
  text-decoration: none;
  transition:
    background 0.15s,
    color 0.15s;
}
.nav__item:hover {
  color: var(--app-text-primary);
  background: var(--app-bg-elevated);
}
.nav__item.is-active {
  color: var(--app-brand);
  background: var(--app-brand-soft);
  font-weight: 500;
}
.nav__item.is-active::before {
  content: '';
  position: absolute;
  left: -12px;
  top: 10px;
  bottom: 10px;
  width: 3px;
  border-radius: 0 3px 3px 0;
  background: var(--app-brand);
}

/* ---------- Main column ---------- */
.body {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-width: 0;
}
.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  height: 60px;
  padding: 0 20px 0 24px;
  background: var(--app-bg-nav);
  border-bottom: 1px solid var(--app-border);
  flex-shrink: 0;
}
.topbar__title {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  white-space: nowrap;
}
.topbar__right {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}
.merchant-select {
  width: 200px;
}
.user {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 36px;
  padding: 0 10px 0 4px;
  border: 1px solid var(--app-border);
  border-radius: 999px;
  background: var(--app-bg-surface);
  color: var(--app-text-secondary);
  cursor: pointer;
}
.user:hover {
  border-color: var(--app-border-strong);
}
.user__avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 50%;
  color: var(--app-brand);
  background: var(--app-brand-soft);
  font-size: 13px;
  font-weight: 600;
}
.user__meta {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  line-height: 1.15;
}
.user__name {
  color: var(--app-text-primary);
  font-size: 13px;
  font-weight: 500;
}
.user__role {
  font-size: 11px;
  color: var(--app-text-muted);
}
.logout-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.content {
  flex: 1;
  overflow: auto;
  padding: 20px 24px 28px;
}

/* ---------- Narrow viewports ---------- */
@media (width <= 1100px) {
  .nav {
    width: 64px;
  }
  .brand {
    justify-content: center;
    padding: 0;
  }
  .brand__text,
  .nav__label {
    display: none;
  }
  .nav__list {
    padding: 14px 10px;
  }
  .nav__item {
    justify-content: center;
    padding: 0;
  }
  .nav__item.is-active::before {
    left: -10px;
  }
}

@media (width <= 760px) {
  .merchant-select {
    width: 140px;
  }
  .user__meta {
    display: none;
  }
  .topbar {
    padding: 0 12px 0 16px;
  }
  .content {
    padding: 16px;
  }
}
</style>
