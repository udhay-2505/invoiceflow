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

/** Download any authenticated API file (path as returned by the API, starting with /api/). */
export function downloadApiFile(apiPath: string, fallbackName: string) {
  return download(apiPath.replace(/^\/api/, ''), {}, fallbackName)
}

/** Pre-filled mailto: draft + PDF URL for the manual "Download & Email" flow. */
export async function getMailtoDraft(kind: 'invoices' | 'estimates', id: string): Promise<MailtoDraft> {
  const { data } = await api.get<ApiSuccess<MailtoDraft>>(`/${kind}/${id}/mailto/`)
  return data.data
}
