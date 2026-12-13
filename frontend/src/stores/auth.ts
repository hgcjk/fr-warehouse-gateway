import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import { api, errorMessage } from '@/api/client'

export type Role = 'viewer' | 'operator' | 'admin'

interface Session {
  token: string
  expiresAt: string
  username: string
  role: Role
}

export interface User {
  username: string
  role: Role
}

const STORAGE_KEY = 'ow-admin-session'
const MAX_TIMEOUT_MS = 2_147_483_647

function isExpired(expiresAt: string): boolean {
  const timestamp = Date.parse(expiresAt)
  return !Number.isFinite(timestamp) || timestamp <= Date.now()
}

function parseSession(raw: string): Session | null {
  try {
    const value = JSON.parse(raw) as Partial<Session> | null
    if (
      value === null ||
      typeof value.token !== 'string' ||
      value.token === '' ||
      typeof value.username !== 'string' ||
      value.username === '' ||
      (value.role !== 'viewer' &&
        value.role !== 'operator' &&
        value.role !== 'admin') ||
      typeof value.expiresAt !== 'string' ||
      isExpired(value.expiresAt)
    ) {
      return null
    }
    return {
      token: value.token,
      expiresAt: value.expiresAt,
      username: value.username,
      role: value.role,
    }
  } catch {
    return null
  }
}

function loadSession(): Session | null {
  const raw = sessionStorage.getItem(STORAGE_KEY)
  if (raw === null) {
    return null
  }
  const session = parseSession(raw)
  if (session === null) {
    sessionStorage.removeItem(STORAGE_KEY)
  }
  return session
}

export const useAuthStore = defineStore('auth', () => {
  const session = ref<Session | null>(loadSession())
  const user = computed<User | null>(() =>
    session.value === null
      ? null
      : { username: session.value.username, role: session.value.role },
  )
  const token = computed(() => session.value?.token ?? '')
  const isLoggedIn = computed(
    () => session.value !== null && !isExpired(session.value.expiresAt),
  )
  const canOperate = computed(
    () => session.value?.role === 'operator' || session.value?.role === 'admin',
  )
  const isAdmin = computed(() => session.value?.role === 'admin')

  let expiryTimer: ReturnType<typeof setTimeout> | null = null

  function clearExpiryTimer(): void {
    if (expiryTimer !== null) {
      clearTimeout(expiryTimer)
      expiryTimer = null
    }
  }

  function persist(): void {
    if (session.value === null) {
      sessionStorage.removeItem(STORAGE_KEY)
      return
    }
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(session.value))
  }

  function logout(): void {
    clearExpiryTimer()
    session.value = null
    persist()
  }

  function scheduleExpiry(): void {
    clearExpiryTimer()
    if (session.value === null) {
      return
    }
    const remaining = Date.parse(session.value.expiresAt) - Date.now()
    if (remaining <= 0) {
      logout()
      return
    }
    if (remaining <= MAX_TIMEOUT_MS) {
      expiryTimer = setTimeout(() => {
        logout()
      }, remaining)
    }
  }

  async function login(username: string, password: string): Promise<void> {
    try {
      const { data, error } = await api.POST('/auth/login', {
        body: { username, password },
      })
      if (error) {
        throw new Error(errorMessage(error))
      }
      if (!data) {
        throw new Error('登录失败，请稍后重试')
      }
      session.value = {
        token: data.access_token,
        expiresAt: data.expires_at,
        username: data.username,
        role: data.role,
      }
      persist()
      scheduleExpiry()
    } catch (error) {
      throw new Error(errorMessage(error))
    }
  }

  scheduleExpiry()

  return { user, token, isLoggedIn, canOperate, isAdmin, login, logout }
})
