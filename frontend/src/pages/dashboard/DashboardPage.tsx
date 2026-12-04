import { useMe } from '../../hooks/useAuth'

/** Placeholder until Phase 6 builds the real dashboard. */
export default function DashboardPage() {
  const { data: user } = useMe()
  return (
    <>
      <h1>Dashboard</h1>
      <p>
        Signed in as {user?.name} ({user?.email}).
      </p>
    </>
  )
}
