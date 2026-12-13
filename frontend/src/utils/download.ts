import { ElMessage } from 'element-plus'

import { errorMessage } from '@/api/client'
import { useAuthStore } from '@/stores/auth'

const REVOKE_DELAY_MS = 60_000

function authHeaders(extra: Record<string, string> = {}): Record<string, string> {
  const auth = useAuthStore()
  if (auth.token === '') {
    return extra
  }
  return { ...extra, Authorization: `Bearer ${auth.token}` }
}

async function responsePayload(response: Response): Promise<unknown> {
  try {
    return await response.json()
  } catch {
    return null
  }
}

function triggerDownload(objectUrl: string, filename: string): void {
  const link = document.createElement('a')
  link.href = objectUrl
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
}

/** Show a blob in a new tab, or download it when the popup is blocked. */
function openObjectUrl(objectUrl: string, filename: string): void {
  const opened = window.open(objectUrl, '_blank')
  if (opened === null) {
    triggerDownload(objectUrl, filename)
  } else {
    opened.opener = null
  }
}

function releaseLater(objectUrl: string): void {
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), REVOKE_DELAY_MS)
}

function todayStamp(): string {
  const now = new Date()
  const month = String(now.getMonth() + 1).padStart(2, '0')
  const day = String(now.getDate()).padStart(2, '0')
  return `${now.getFullYear()}${month}${day}`
}

/**
 * Fetch a label PDF with the bearer token, then show it in a new tab.
 * Labels used to be opened with a plain <a href="/api/...">, which the API now
 * rejects without an Authorization header. If the browser blocks the popup,
 * fall back to downloading the blob.
 */
export async function openLabelPdf(shipmentId: number): Promise<void> {
  try {
    const response = await fetch(`/api/shipments/${shipmentId}/label.pdf`, {
      headers: authHeaders(),
    })
    if (!response.ok) {
      throw new Error(errorMessage(await responsePayload(response)))
    }

    const objectUrl = URL.createObjectURL(await response.blob())
    openObjectUrl(objectUrl, `label-${shipmentId}.pdf`)
    releaseLater(objectUrl)
  } catch (error) {
    ElMessage.error(errorMessage(error))
  }
}

/**
 * Merge several shipment labels into one PDF. The backend reports shipments it
 * could not print in X-Skipped-Shipments; they are listed to the operator.
 */
export async function openBatchLabels(shipmentIds: number[]): Promise<void> {
  if (shipmentIds.length === 0) {
    return
  }
  try {
    const response = await fetch('/api/shipments/labels/batch.pdf', {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ shipment_ids: shipmentIds }),
    })
    if (!response.ok) {
      throw new Error(errorMessage(await responsePayload(response)))
    }

    const skipped = (response.headers.get('X-Skipped-Shipments') ?? '')
      .split(',')
      .map((value) => value.trim())
      .filter((value) => value !== '')
    if (skipped.length > 0) {
      ElMessage.warning(`以下运单没有可打印的面单，已跳过：${skipped.join('、')}`)
    }

    const objectUrl = URL.createObjectURL(await response.blob())
    openObjectUrl(objectUrl, `labels-batch-${todayStamp()}.pdf`)
    releaseLater(objectUrl)
  } catch (error) {
    ElMessage.error(errorMessage(error))
  }
}

/** Download a protected CSV with the bearer token. */
export async function downloadCsv(url: string, filename: string): Promise<void> {
  try {
    const response = await fetch(url, { headers: authHeaders() })
    if (!response.ok) {
      throw new Error(errorMessage(await responsePayload(response)))
    }

    const objectUrl = URL.createObjectURL(await response.blob())
    triggerDownload(objectUrl, filename)
    releaseLater(objectUrl)
    ElMessage.success('已开始下载')
  } catch (error) {
    ElMessage.error(errorMessage(error))
  }
}
