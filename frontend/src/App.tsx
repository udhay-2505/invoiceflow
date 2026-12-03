import { Route, Routes } from 'react-router-dom'
import { errorMessage } from './api/client'
import { useHealth } from './hooks/useHealth'

function HealthBadge() {
  const { isPending, isError, error } = useHealth()
  if (isPending) return <p className="status">Checking API…</p>
  if (isError) return <p className="status status-error">API unreachable: {errorMessage(error)}</p>
  return <p className="status status-ok">API connected</p>
}

function Home() {
  return (
    <main className="shell">
      <h1>InvoiceFlow</h1>
      <HealthBadge />
    </main>
  )
}

export default function App() {
  return (
    <Routes>
      <Route path="*" element={<Home />} />
    </Routes>
  )
}
