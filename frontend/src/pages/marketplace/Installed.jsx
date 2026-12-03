import { Link, useOutletContext } from 'react-router-dom'
import { Boxes } from 'lucide-react'
import LoadingState from '../../components/LoadingState'
import ErrorState from '../../components/ErrorState'
import EmptyState from '../../components/EmptyState'
import { errorText } from '../../services/marketplaceService'
import { Section, StatusPill, Pill, btnPrimary } from '../../components/marketplace/shared'

export default function Installed() {
  const { overview, error, loading, blocked, reloadOverview } = useOutletContext()
  if (loading && !overview) return <LoadingState label="Loading installed plugins..." />
  if (error) return <ErrorState message={blocked || errorText(error, 'Could not load installed plugins.')} onRetry={reloadOverview} />
  const items = overview.installed
  return (
    <Section title="Installed plugins" icon={Boxes} id="installed">
      {items.length === 0 ? (
        <EmptyState title="No plugins installed" description="Inspect a signed package to install your first plugin." />
      ) : (
        <ul className="divide-y divide-white/10" aria-label="Installed plugins">
          {items.map((p) => (
            <li key={p.plugin_id} className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <Link to={`/marketplace/installed/${encodeURIComponent(p.plugin_id)}`} className="font-semibold text-slate-100 hover:underline">{p.name}</Link>
                <span className="ml-2 text-xs text-slate-500">v{p.active_version} · {p.plugin_id}</span>
                {!p.execution.available && p.execution.reasons?.length > 0 && <p className="mt-1 text-xs text-amber-300">Cannot run: {p.execution.reasons.map((r) => r.message).join(' ')}</p>}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <StatusPill status={p.status} />
                <Pill tone={p.verification.status === 'verified' ? 'good' : 'bad'}>package {p.verification.status}</Pill>
                <Pill tone={p.execution.available ? 'good' : 'warn'}>{p.execution.available ? 'can run' : 'execution blocked'}</Pill>
                <Link to={`/marketplace/installed/${encodeURIComponent(p.plugin_id)}`} className={btnPrimary}>Manage</Link>
              </div>
            </li>
          ))}
        </ul>
      )}
    </Section>
  )
}
