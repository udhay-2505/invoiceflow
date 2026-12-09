import axios from 'axios'
import { useRef, useState, type DragEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { uploadDocument } from '../../api/invoices'
import type { ApiErrorBody, InvoiceDirection } from '../../types/api'

const MAX_BYTES = 10 * 1024 * 1024
const ACCEPTED_TYPES = ['application/pdf', 'image/jpeg', 'image/png', 'image/webp']
const ACCEPTED_EXTENSIONS = ['.pdf', '.jpg', '.jpeg', '.png', '.webp']
const ACCEPT_ATTR = [...ACCEPTED_TYPES, ...ACCEPTED_EXTENSIONS].join(',')

/** Client-side pre-check; the server re-validates the real type and size. */
function precheck(file: File): string | null {
  const name = file.name.toLowerCase()
  const typeOk =
    ACCEPTED_TYPES.includes(file.type) || ACCEPTED_EXTENSIONS.some((ext) => name.endsWith(ext))
  if (!typeOk) return `"${file.name}" isn't supported. Upload a PDF, JPG, JPEG, PNG or WebP file.`
  if (file.size === 0) return `"${file.name}" is empty.`
  if (file.size > MAX_BYTES)
    return `"${file.name}" is ${(file.size / 1_048_576).toFixed(1)} MB. The limit is 10 MB.`
  return null
}

function uploadErrorMessage(error: unknown): string {
  if (axios.isAxiosError<ApiErrorBody>(error)) {
    if (!error.response) return 'Could not reach the server. Check your connection and try again.'
    if (error.response.status === 413) return 'The file is too large. The limit is 10 MB.'
    const body = error.response.data?.error
    const fieldMessage = body?.fields?.file?.[0] ?? body?.fields?.direction?.[0]
    if (fieldMessage) return fieldMessage
    if (error.response.status >= 500) return 'The server had a problem saving the file. Please try again.'
    if (body?.message) return body.message
  }
  return 'Upload failed. Please try again.'
}

export function UploadPanel() {
  const navigate = useNavigate()
  const inputRef = useRef<HTMLInputElement>(null)
  const [direction, setDirection] = useState<InvoiceDirection>('incoming')
  const [dragging, setDragging] = useState(false)
  const [progress, setProgress] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)
  const uploading = progress !== null

  async function handleFile(file: File | undefined) {
    if (!file || uploading) return
    setError(null)
    const problem = precheck(file)
    if (problem) {
      setError(problem)
      return
    }
    setProgress(0)
    try {
      const result = await uploadDocument(file, direction, setProgress)
      navigate(`/invoices/${result.invoice_id}/review`)
    } catch (err) {
      setError(uploadErrorMessage(err))
      setProgress(null)
    } finally {
      if (inputRef.current) inputRef.current.value = ''
    }
  }

  const onDrop = (event: DragEvent) => {
    event.preventDefault()
    setDragging(false)
    handleFile(event.dataTransfer.files[0])
  }

  return (
    <section className="upload-panel" aria-label="Upload an invoice">
      <div className="upload-direction" role="radiogroup" aria-label="Invoice direction">
        <span className="small muted">This invoice is</span>
        <div className="segmented">
          {(['incoming', 'outgoing'] as const).map((d) => (
            <button
              key={d}
              type="button"
              role="radio"
              aria-checked={direction === d}
              aria-pressed={direction === d}
              disabled={uploading}
              onClick={() => setDirection(d)}
            >
              {d === 'incoming' ? 'Incoming — a customer owes us' : 'Outgoing — we owe a supplier'}
            </button>
          ))}
        </div>
      </div>

      <div
        className={`dropzone${dragging ? ' dropzone-active' : ''}${uploading ? ' dropzone-busy' : ''}`}
        onDragOver={(e) => {
          e.preventDefault()
          setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        onClick={() => !uploading && inputRef.current?.click()}
        onKeyDown={(e) => {
          if ((e.key === 'Enter' || e.key === ' ') && !uploading) {
            e.preventDefault()
            inputRef.current?.click()
          }
        }}
        role="button"
        tabIndex={0}
        aria-disabled={uploading}
        aria-describedby="upload-help"
      >
        {uploading ? (
          <div className="upload-progress" aria-live="polite">
            <span>Uploading… {Math.round((progress ?? 0) * 100)}%</span>
            <progress max={1} value={progress ?? 0} />
          </div>
        ) : (
          <>
            <strong>Drop an invoice here or click to choose a file</strong>
            <span id="upload-help" className="small muted">
              PDF, JPG, PNG or WebP · up to 10 MB
            </span>
          </>
        )}
        <input
          ref={inputRef}
          type="file"
          accept={ACCEPT_ATTR}
          hidden
          onChange={(e) => handleFile(e.target.files?.[0])}
        />
      </div>

      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
    </section>
  )
}
