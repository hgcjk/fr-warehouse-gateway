import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

export type Role = 'viewer' | 'operator'

interface User {
  username: string
  role: Role
}

const STORAGE_KEY = 'ow-admin-user'

/**
 * Week 1 placeholder: the backend has no /auth yet (JWT + roles arrive in week 3,
 * ADR 0005). Until then the two demo accounts are recognised here so the layout,
 * route guard and role-based UI can be built and reviewed. This is NOT security:
 * the backend will enforce permissions.
 */
const DEMO_ACCOUNTS: Record<string, Role> = { viewer: 'viewer', operator: 'operator' }

function loadUser(): User | null {
  const raw = sessionStorage.getItem(STORAGE_KEY)
  return raw ? (JSON.parse(raw) as User) : null
}

export const useAuthStore = defineStore('auth', () => {
  const user = ref<User | null>(loadUser())
  const isLoggedIn = computed(() => user.value !== null)
  const canOperate = computed(() => user.value?.role === 'operator')

  async function login(username: string, password: string): Promise<void> {
    const role = DEMO_ACCOUNTS[username]
    if (!role || password !== 'demo') {
      throw new Error('用户名或密码错误')
    }
    user.value = { username, role }
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(user.value))
  }

  function logout(): void {
    user.value = null
    sessionStorage.removeItem(STORAGE_KEY)
  }

  return { user, isLoggedIn, canOperate, login, logout }
})
