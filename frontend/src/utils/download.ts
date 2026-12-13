import { ElMessage } from 'element-plus'

import { errorMessage } from '@/api/client'
import { useAuthStore } from '@/stores/auth'

const REVOKE_DELAY_MS = 60_000

function triggerDownload(objectUrl: string, shipmentId: number): void {
  const link = document.createElement('a')
  link.href = objectUrl
  link.download = `label-${shipmentId}.pdf`
  document.body.appendChild(link)
  link.click()
  link.remove()
}

/**
 * Fetch a label PDF with the bearer token, then show it in a new tab.
 * Labels used to be opened with a plain <a href="/api/...">, which the API now
 * rejects without an Authorization header. If the browser blocks the popup,
 * fall back to downloading the blob.
 */
export async function openLabelPdf(shipmentId: number): Promise<void> {
  const auth = useAuthStore()
  try {
    const response = await fetch(`/api/shipments/${shipmentId}/label.pdf`, {
      headers:
        auth.token === '' ? {} : { Authorization: `Bearer ${auth.token}` },
    })
    if (!response.ok) {
      let payload: unknown = null
      try {
        payload = await response.json()
      } catch {
        payload = null
      }
      throw new Error(errorMessage(payload))
    }

    const objectUrl = URL.createObjectURL(await response.blob())
    const opened = window.open(objectUrl, '_blank')
    if (opened === null) {
      triggerDownload(objectUrl, shipmentId)
    } else {
      opened.opener = null
    }
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), REVOKE_DELAY_MS)
  } catch (error) {
    ElMessage.error(errorMessage(error))
  }
}
