/** Response shapes shared by every endpoint (ARCHITECTURE.md section 10). */

export interface ApiSuccess<T> {
  data: T
}

export interface PageMeta {
  total: number
  page: number
  page_size: number
}

export interface ApiPage<T> {
  data: T[]
  meta: PageMeta
}

export interface ApiErrorBody {
  error: {
    message: string
    code: string
    fields?: Record<string, string[]>
  }
}

export interface HealthResponse {
  status: 'ok'
}
