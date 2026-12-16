/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Google OAuth client ID. Unset = the "Sign in with Google" button is hidden. */
  readonly VITE_GOOGLE_CLIENT_ID?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
