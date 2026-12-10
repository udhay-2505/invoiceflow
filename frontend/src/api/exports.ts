import type { InvoiceListParams } from './invoices'
import type { ApiSuccess, MailtoDraft } from '../types/api'
import { api } from './client'

export interface PaymentExportParams {
  invoice_id?: string
  party_id?: string
  direction?: 'incoming' | 'outgoing'
  date_from?: string
  date_to?: string
}

/** The filename from Content-Disposition, or a fallback. */
function filenameFrom(header: string | undefined, fallback: string): string {
  const match = /filename="?([^";]+)"?/i.exec(header ?? '')
  return match?.[1] ?? fallback
}

/** Fetch a file and hand it to the browser as a download, without navigating away. */
async function download(url: string, params: object, fallbackName: string): Promise<void> {
  const response = await api.get<Blob>(url, { params, responseType: 'blob' })
  const href = URL.createObjectURL(response.data)
  try {
    const link = document.createElement('a')
    link.href = href
    link.download = filenameFrom(response.headers['content-disposition'], fallbackName)
    document.body.appendChild(link)
    link.click()
    link.remove()
  } finally {
    // Give the browser a moment to start the download before releasing the blob.
    setTimeout(() => URL.revokeObjectURL(href), 1000)
  }
}

/** Same filters as the invoice list; page/page_size are not sent (exports everything). */
export function exportInvoicesCsv(params: Omit<InvoiceListParams, 'page' | 'page_size'>) {
  return download('/export/invoices/csv/', params, 'invoices.csv')
}

export function exportPaymentsCsv(params: PaymentExportParams) {
  return download('/export/payments/csv/', params, 'payments.csv')
}

/** Branded PDF of a confirmed invoice ("TAX INVOICE" / "BILL"). */
export function downloadInvoicePdf(id: string) {
  return download(`/invoices/${id}/pdf/`, {}, 'invoice.pdf')
}

export interface ApiFile {
  blob: Blob
  filename: string
}

/** Fetch an authenticated API file (path as the API returns it, starting with /api/) into
 * memory, so it can be saved later without any network wait (see saveFile). */
export async function fetchApiFile(apiPath: string, fallbackName: string): Promise<ApiFile> {
  const response = await api.get<Blob>(apiPath.replace(/^\/api/, ''), { responseType: 'blob' })
  return { blob: response.data, filename: filenameFrom(response.headers['content-disposition'], fallbackName) }
}

/** Save an in-memory file as a download. Synchronous: safe inside a click handler, and a
 * blob download isn't a navigation, so a mailto: opened right after doesn't cancel it. */
export function saveFile({ blob, filename }: ApiFile): void {
  const href = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = href
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  // Release the memory once the download has had time to start (cleanup only).
  setTimeout(() => URL.revokeObjectURL(href), 60_000)
}

/** Pre-filled mailto: draft + PDF URL for the manual "Download & Email" flow. */
export async function getMailtoDraft(kind: 'invoices' | 'estimates', id: string): Promise<MailtoDraft> {
  const { data } = await api.get<ApiSuccess<MailtoDraft>>(`/${kind}/${id}/mailto/`)
  return data.data
}
