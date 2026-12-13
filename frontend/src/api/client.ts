import { ElMessage } from 'element-plus'
import createClient from 'openapi-fetch'
import type { Middleware } from 'openapi-fetch'

import { router } from '@/router'
import { useAuthStore } from '@/stores/auth'
import type { paths } from './schema'

/**
 * Typed client generated from api/openapi.yaml (npm run gen:api).
 * Same-origin "/api": Vite proxies it in dev, Caddy in production.
 */
export const api = createClient<paths>({ baseUrl: '/api' })

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

/** Collect the first three validation messages from ErrorResponse.details. */
function validationMessages(details: unknown): string[] {
  if (!Array.isArray(details)) {
    return []
  }
  return details
    .map((item) => (isRecord(item) && typeof item.msg === 'string' ? item.msg : ''))
    .filter((message) => message !== '')
    .slice(0, 3)
}

/**
 * Turn anything thrown/returned by the API into a user-facing Chinese message.
 * Handles the shared ErrorResponse, FastAPI's validation body and network errors.
 */
export function errorMessage(error: unknown): string {
  if (error instanceof TypeError) {
    return '无法连接后端'
  }
  if (isRecord(error)) {
    if (typeof error.message === 'string' && error.message !== '') {
      const details = validationMessages(error.details)
      return details.length > 0 ? `${error.message}：${details.join('；')}` : error.message
    }
    if (Array.isArray(error.detail)) {
      const details = validationMessages(error.detail)
      return details.length > 0 ? details.join('；') : '请求参数不合法'
    }
    if (typeof error.detail === 'string' && error.detail !== '') {
      return error.detail
    }
  }
  if (error instanceof Error && error.message !== '') {
    return error.message
  }
  if (typeof error === 'string' && error !== '') {
    return error
  }
  return '请求失败'
}

/** Attach the JWT of the logged-in user to every request when there is one. */
const authHeader: Middleware = {
  onRequest({ request }) {
    const auth = useAuthStore()
    if (auth.token !== '') {
      request.headers.set('Authorization', `Bearer ${auth.token}`)
    }
    return request
  },
}

/**
 * Every failure is surfaced here; the health badge reports its own state and the
 * login page shows its own validation errors.
 */
let redirectingToLogin = false

const errorToast: Middleware = {
  async onResponse({ response, schemaPath }) {
    if (response.ok || schemaPath === '/health' || schemaPath === '/auth/login') {
      return
    }
    let payload: unknown = null
    try {
      payload = await response.clone().json()
    } catch {
      payload = null
    }

    if (response.status === 401) {
      const auth = useAuthStore()
      auth.logout()
      if (!redirectingToLogin) {
        redirectingToLogin = true
        ElMessage.error('登录已过期，请重新登录')
        const current = router.currentRoute.value
        const redirect = current.path === '/login' ? null : current.fullPath
        void router.replace({
          path: '/login',
          query: redirect === null ? {} : { redirect },
        })
        window.setTimeout(() => {
          redirectingToLogin = false
        }, 1000)
      }
      return
    }

    // A 403 carries the backend's "forbidden" message, which errorMessage() keeps.
    ElMessage.error(errorMessage(payload))
  },
  onError({ schemaPath }) {
    if (schemaPath === '/health' || schemaPath === '/auth/login') {
      return
    }
    ElMessage.error('无法连接后端')
  },
}

api.use(authHeader)
api.use(errorToast)
