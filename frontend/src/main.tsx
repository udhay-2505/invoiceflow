import axios from 'axios'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App.tsx'
import './styles/tokens.css'
import './index.css'
import './styles/legacy.css'
import './styles/global.css'
import './styles/ui.css'
import './styles/layout.css'
import { ToastProvider } from './components/ui/Toast'

const MAX_RETRIES = 2

/** Retry only what might succeed next time: network failures and 5xx. A 4xx (not found,
 * forbidden, expired link, validation) is final, so the error shows at once instead of
 * after ~7 s of retries with backoff. */
function shouldRetry(failureCount: number, error: unknown): boolean {
  if (failureCount >= MAX_RETRIES) return false
  if (!axios.isAxiosError(error)) return false
  const status = error.response?.status
  return status === undefined || status >= 500
}

const queryClient = new QueryClient({
  defaultOptions: { queries: { refetchOnWindowFocus: false, retry: shouldRetry } },
})

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <BrowserRouter>
          <App />
        </BrowserRouter>
      </ToastProvider>
    </QueryClientProvider>
  </StrictMode>,
)
