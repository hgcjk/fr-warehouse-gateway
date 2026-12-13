import createClient from 'openapi-fetch'

import type { paths } from './schema'

/**
 * Typed client generated from api/openapi.yaml (npm run gen:api).
 * Same-origin "/api": Vite proxies it in dev, Caddy in production.
 */
export const api = createClient<paths>({ baseUrl: '/api' })
