import { useEffect, useState } from 'react'
import { Link, useOutletContext } from 'react-router-dom'
import { Search, PackageCheck, FileArchive } from 'lucide-react'
import Card from '../../components/Card'
import LoadingState from '../../components/LoadingState'
import ErrorState from '../../components/ErrorState'
import EmptyState from '../../components/EmptyState'
import { useAsyncResource } from '../../hooks/useAsyncResource'
import { getCatalogue, errorText } from '../../services/marketplaceService'
import { Pill, StatusPill, Section, inputCls, btnPrimary } from '../../components/marketplace/shared'

export default function MarketplaceHome() {
  const { overview, blocked } = useOutletContext()
  const [query, setQuery] = useState('')
  const [debounced, setDebounced] = useState('')
  const [category, setCategory] = useState('')
  const [categories, setCategories] = useState([])

  useEffect(() => { const t = setTimeout(() => setDebounced(query.trim()), 250); return () => clearTimeout(t) }, [query])
  const { data, error, loading, reload } = useAsyncResource(() => getCatalogue({ query: debounced, category }), [debounced, category])

  // Categories come from the server's own (unfiltered) result the first time it is seen.
  useEffect(() => {
    if (data && !debounced && !category) setCategories([...new Set(data.plugins.map((p) => p.category).filter(Boolean))].sort())
  }, [data, debounced, category])

  const plugins = data?.plugins || []
  return (
    <div className="space-y-4">
      <Section title="Install a signed package" icon={FileArchive} id="install-cta"
        action={<Link to="/marketplace/install" className={btnPrimary}>Inspect or install a package</Link>}>
        <p className="text-sm text-slate-400">
          Only signed <code>.lgpkg</code> packages from a trusted publisher can be installed. Upload one to see exactly what it is allowed to do before anything is installed.
          {overview && <> This organization has <strong>{overview.installed.length}</strong> installed plugin(s) and <strong>{overview.pending_requests}</strong> pending request(s).</>}
          {blocked && ' The runtime is currently blocked, so packages cannot be installed.'}
        </p>
      </Section>

      <Section title="Curated catalogue (descriptions only)" icon={PackageCheck} id="catalogue">
        <p className="mb-3 text-sm text-amber-300">
          {data?.execution_policy || 'Catalogue entries are metadata only.'} They are not packages: nothing here is signed, verified, installable or executable.
        </p>
        <form role="search" onSubmit={(e) => e.preventDefault()} className="mb-4 flex flex-col gap-2 sm:flex-row">
          <div className="relative flex-1">
            <Search size={14} className="pointer-events-none absolute left-3 top-3 text-slate-500" aria-hidden="true" />
            <input aria-label="Search catalogue" className={`${inputCls} pl-9`} placeholder="Search by name, description or id" value={query} onChange={(e) => setQuery(e.target.value)} />
          </div>
          <select aria-label="Filter by category" className={`${inputCls} sm:w-56`} value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="">All categories</option>
            {categories.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </form>
        {loading && <LoadingState label="Loading catalogue..." />}
        {error && <ErrorState message={errorText(error, 'Could not load the catalogue.')} onRetry={reload} />}
        {!loading && !error && plugins.length === 0 && <EmptyState title="No catalogue entries match" description="Try a different search or category." />}
        {!loading && !error && plugins.length > 0 && (
          <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3" aria-label="Catalogue entries">
            {plugins.map((p) => (
              <li key={p.id}>
                <Card className="flex h-full flex-col p-4">
                  <div className="flex items-start justify-between gap-2">
                    <h3 className="font-semibold text-slate-100">{p.name}</h3>
                    <Pill tone="warn" title="Cannot be installed or executed">metadata only</Pill>
                  </div>
                  <p className="mt-1 text-xs text-slate-500">v{p.version} · {p.publisher} · {p.category}</p>
                  <p className="mt-2 flex-1 text-sm text-slate-400">{p.description}</p>
                  <Link to={`/marketplace/catalogue/${encodeURIComponent(p.id)}`} className="mt-3 text-sm font-medium text-cyan-400 hover:underline">View details</Link>
                </Card>
              </li>
            ))}
          </ul>
        )}
      </Section>

      {overview?.installed?.length > 0 && (
        <Section title="Installed in your organization" id="home-installed" action={<Link to="/marketplace/installed" className="text-sm text-cyan-400 hover:underline">Manage</Link>}>
          <ul className="divide-y divide-white/10">
            {overview.installed.map((p) => (
              <li key={p.plugin_id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
                <Link to={`/marketplace/installed/${encodeURIComponent(p.plugin_id)}`} className="text-slate-200 hover:underline">{p.name} <span className="text-slate-500">v{p.active_version}</span></Link>
                <span className="flex gap-2"><StatusPill status={p.status} /><StatusPill status={p.verification.status} /></span>
              </li>
            ))}
          </ul>
        </Section>
      )}
    </div>
  )
}
