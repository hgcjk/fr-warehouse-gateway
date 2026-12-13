import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import { api, errorMessage } from '@/api/client'
import type { components } from '@/api/schema'

type MerchantOut = components['schemas']['MerchantOut']

/** sessionStorage key; the chosen merchant lasts for the browser session. */
const STORAGE_KEY = 'ow-admin-merchant'

export const useMerchantStore = defineStore('merchant', () => {
  const merchants = ref<MerchantOut[]>([])
  const currentCode = ref<string>(sessionStorage.getItem(STORAGE_KEY) ?? '')
  const loading = ref(false)
  const loaded = ref(false)
  const error = ref('')

  let loadPromise: Promise<void> | null = null

  const currentMerchant = computed(
    () => merchants.value.find((merchant) => merchant.code === currentCode.value) ?? null,
  )

  function persist(code: string): void {
    if (code === '') {
      sessionStorage.removeItem(STORAGE_KEY)
      return
    }
    sessionStorage.setItem(STORAGE_KEY, code)
  }

  /** Switch the active merchant; unknown codes are ignored. */
  function setMerchant(code: string): void {
    if (!merchants.value.some((merchant) => merchant.code === code)) {
      return
    }
    currentCode.value = code
    persist(code)
  }

  /**
   * Load the merchant list once. The stored choice wins while it still exists,
   * otherwise the first merchant becomes active.
   */
  async function loadMerchants(force = false): Promise<void> {
    if (loaded.value && !force) {
      return
    }
    if (loadPromise !== null) {
      return loadPromise
    }
    loadPromise = (async () => {
      loading.value = true
      error.value = ''
      try {
        const { data, error: requestError } = await api.GET('/merchants')
        if (requestError) {
          error.value = errorMessage(requestError)
          return
        }
        merchants.value = data ?? []
        const codes = merchants.value.map((merchant) => merchant.code)
        if (!codes.includes(currentCode.value)) {
          currentCode.value = codes[0] ?? ''
          persist(currentCode.value)
        }
        loaded.value = true
      } catch (caught) {
        error.value = errorMessage(caught)
      } finally {
        loading.value = false
        loadPromise = null
      }
    })()
    return loadPromise
  }

  return {
    merchants,
    currentCode,
    currentMerchant,
    loading,
    loaded,
    error,
    setMerchant,
    loadMerchants,
  }
})
