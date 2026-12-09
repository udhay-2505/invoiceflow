import axios from 'axios'
import { useParams } from 'react-router-dom'
import { useUnsubscribe } from '../../hooks/useParties'

interface ExpiredBody {
  workspace_name?: string | null
  workspace_email?: string | null
}

/** /unsubscribe/:token — the link in payment reminder emails (no app shell). The opt-out is
 *  made by this page's request, not by opening the link, so mail scanners can't trigger it. */
export default function UnsubscribePage() {
  const { token = '' } = useParams()
  const { data, isPending, isError, error } = useUnsubscribe(token)

  let content
  if (isPending) {
    content = <p className="muted">Updating your preferences…</p>
  } else if (isError) {
    const body = (axios.isAxiosError(error) ? error.response?.data : null) as ExpiredBody | null
    content = (
      <>
        <h1>Link expired</h1>
        <p>
          This unsubscribe link has expired.
          {body?.workspace_email ? (
            <>
              {' '}
              Contact <a href={`mailto:${body.workspace_email}`}>{body.workspace_email}</a> to opt out.
            </>
          ) : (
            ' Contact the sender of the reminder to opt out.'
          )}
        </p>
      </>
    )
  } else {
    content = (
      <>
        <h1>Unsubscribed</h1>
        <p role="status">
          You have been unsubscribed from payment reminders for invoices from <strong>{data.workspace_name}</strong>.
        </p>
        <p className="muted small">
          You may still receive invoices and other messages they send you directly.
          {data.workspace_email && (
            <>
              {' '}
              Changed your mind? Contact <a href={`mailto:${data.workspace_email}`}>{data.workspace_email}</a>.
            </>
          )}
        </p>
      </>
    )
  }

  return (
    <main className="portal-page">
      <div className="portal-card portal-card-narrow">{content}</div>
    </main>
  )
}
