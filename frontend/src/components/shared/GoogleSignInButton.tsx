import { useEffect, useRef, useState } from 'react'
import { errorMessage } from '../../api/client'
import { useGoogleSignIn } from '../../hooks/useAuth'

/** Google OAuth client ID, inlined at build time. Unset = the button isn't shown at all. */
const CLIENT_ID = import.meta.env.VITE_GOOGLE_CLIENT_ID
const GSI_SRC = 'https://accounts.google.com/gsi/client'

interface CredentialResponse {
  credential: string
}

interface GoogleAccountsId {
  initialize(config: {
    client_id: string
    callback: (response: CredentialResponse) => void
    ux_mode?: 'popup' | 'redirect'
  }): void
  renderButton(
    parent: HTMLElement,
    options: {
      type?: 'standard' | 'icon'
      theme?: 'outline' | 'filled_blue' | 'filled_black'
      size?: 'large' | 'medium' | 'small'
      text?: 'signin_with' | 'signup_with' | 'continue_with'
      shape?: 'rectangular' | 'pill'
      logo_alignment?: 'left' | 'center'
      width?: number
    },
  ): void
}

declare global {
  interface Window {
    google?: { accounts?: { id?: GoogleAccountsId } }
  }
}

let gsiLoading: Promise<GoogleAccountsId> | null = null

/** Load Google Identity Services once per page; a failed load can be retried. */
function loadGsi(): Promise<GoogleAccountsId> {
  const ready = window.google?.accounts?.id
  if (ready) return Promise.resolve(ready)
  gsiLoading ??= new Promise<GoogleAccountsId>((resolve, reject) => {
    const script = document.createElement('script')
    script.src = GSI_SRC
    script.async = true
    script.onload = () => {
      const id = window.google?.accounts?.id
      if (id) resolve(id)
      else reject(new Error('Google sign-in failed to load.'))
    }
    script.onerror = () => {
      script.remove()
      gsiLoading = null
      reject(new Error('Google sign-in failed to load.'))
    }
    document.head.appendChild(script)
  })
  return gsiLoading
}

interface Props {
  /** The wording Google renders on the button. */
  text: 'signin_with' | 'signup_with'
  /** Called once the session is set (same state as after a password login). */
  onSuccess: () => void
  onError: (message: string) => void
}

/**
 * "Sign in with Google" for the login and register pages. Google's button returns an ID
 * token, which /api/auth/google/ verifies and turns into the normal session cookie.
 */
export function GoogleSignInButton({ text, onSuccess, onError }: Props) {
  const containerRef = useRef<HTMLDivElement>(null)
  const [loadFailed, setLoadFailed] = useState(false)
  const googleSignIn = useGoogleSignIn()

  // Google keeps the callback from initialize(); route it through a ref so it always
  // sees the latest props without re-initializing.
  const handleCredential = useRef<(credential: string) => void>(() => {})
  useEffect(() => {
    handleCredential.current = (credential) => {
      googleSignIn.mutateAsync(credential).then(onSuccess, (error: unknown) => onError(errorMessage(error)))
    }
  }, [googleSignIn, onSuccess, onError])

  useEffect(() => {
    if (!CLIENT_ID) return
    let cancelled = false
    loadGsi().then(
      (gsi) => {
        const container = containerRef.current
        if (cancelled || !container) return
        gsi.initialize({
          client_id: CLIENT_ID,
          callback: (response) => handleCredential.current(response.credential),
          ux_mode: 'popup',
        })
        gsi.renderButton(container, {
          type: 'standard',
          theme: 'outline',
          size: 'large',
          text,
          shape: 'rectangular',
          logo_alignment: 'center',
          // Google accepts 200–400px; match the form's width.
          width: Math.min(400, Math.max(200, container.clientWidth)),
        })
      },
      () => {
        if (!cancelled) setLoadFailed(true)
      },
    )
    return () => {
      cancelled = true
    }
  }, [text])

  if (!CLIENT_ID) return null

  return (
    <div className="google-signin">
      <div className="auth-divider" role="separator">
        <span>or</span>
      </div>
      <div ref={containerRef} className="google-signin-button" aria-busy={googleSignIn.isPending} />
      {googleSignIn.isPending && <small className="auth-intro">Signing in with Google…</small>}
      {loadFailed && (
        <small className="field-error">Google sign-in couldn't load. Check your connection and refresh.</small>
      )}
    </div>
  )
}
