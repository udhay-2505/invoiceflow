import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { errorMessage } from '../../api/client'
import { switchWorkspace } from '../../api/team'
import { useWorkspaces } from '../../hooks/useTeam'

/**
 * Workspace name under the wordmark. With more than one workspace it is a compact select:
 * switching changes the session's active workspace and reloads the app in it.
 */
export function WorkspaceName({ name }: { name: string }) {
  const queryClient = useQueryClient()
  const { data: workspaces } = useWorkspaces()
  const [switching, setSwitching] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  if (!workspaces || workspaces.length <= 1) {
    return (
      <span className="sidebar-workspace" title={name}>
        {name}
      </span>
    )
  }
  const active = workspaces.find((w) => w.is_active)
  return (
    <label className="sidebar-workspace-switch" title={problem ?? 'Switch workspace'}>
      <span className="visually-hidden">Workspace</span>
      <select
        value={active?.id ?? ''}
        disabled={switching}
        aria-invalid={!!problem}
        onChange={async (e) => {
          setSwitching(true)
          setProblem(null)
          try {
            await switchWorkspace(e.target.value)
            queryClient.clear()
            window.location.assign('/dashboard') // reload everything in the new workspace
          } catch (error) {
            setProblem(errorMessage(error))
            setSwitching(false)
          }
        }}
      >
        {workspaces.map((w) => (
          <option key={w.id} value={w.id}>
            {w.name}
            {w.role !== 'owner' ? ` (${w.role})` : ''}
          </option>
        ))}
      </select>
    </label>
  )
}
