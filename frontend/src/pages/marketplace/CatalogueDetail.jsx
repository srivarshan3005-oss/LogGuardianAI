import { Link, useParams } from 'react-router-dom'
import LoadingState from '../../components/LoadingState'
import ErrorState from '../../components/ErrorState'
import { useAsyncResource } from '../../hooks/useAsyncResource'
import { getCatalogue, errorText } from '../../services/marketplaceService'
import { Pill, Section } from '../../components/marketplace/shared'

export default function CatalogueDetail() {
  const { id } = useParams()
  const { data, error, loading, reload } = useAsyncResource(() => getCatalogue(), [])
  if (loading) return <LoadingState label="Loading plugin..." />
  if (error) return <ErrorState message={errorText(error, 'Could not load the catalogue.')} onRetry={reload} />
  const p = data.plugins.find((x) => x.id === id)
  if (!p) {
    return (
      <Section title="Plugin not found" id="cat-missing">
        <p className="text-sm text-slate-400">There is no catalogue entry with id <code>{id}</code>.</p>
        <Link to="/marketplace" className="mt-3 inline-block text-sm text-cyan-400 hover:underline">Back to Browse</Link>
      </Section>
    )
  }
  return (
    <div className="space-y-4">
      <Link to="/marketplace" className="text-sm text-cyan-400 hover:underline">← Back to Browse</Link>
      <Section title={p.name} id="cat-detail" action={<Pill tone="warn">metadata only</Pill>}>
        <p className="text-sm text-slate-300">{p.description}</p>
        <dl className="mt-4 grid gap-2 text-sm sm:grid-cols-2">
          <div><dt className="text-xs text-slate-500">ID</dt><dd><code>{p.id}</code></dd></div>
          <div><dt className="text-xs text-slate-500">Version</dt><dd>{p.version}</dd></div>
          <div><dt className="text-xs text-slate-500">Publisher</dt><dd>{p.publisher}</dd></div>
          <div><dt className="text-xs text-slate-500">Category</dt><dd>{p.category}</dd></div>
          <div><dt className="text-xs text-slate-500">Declared capabilities</dt><dd>{(p.capabilities || []).join(', ') || 'none'}</dd></div>
          <div><dt className="text-xs text-slate-500">Declared permissions</dt><dd>{(p.permissions || []).join(', ') || 'none'}</dd></div>
        </dl>
      </Section>
      <Section title="Security status" id="cat-security">
        <ul className="list-disc space-y-1 pl-5 text-sm text-slate-400">
          <li>This entry is a description only. It has no signed package, so no signature, integrity or revocation check applies.</li>
          <li>It cannot be installed, enabled or executed from the marketplace.</li>
          <li>To run a real plugin, obtain a signed <code>.lgpkg</code> package and <Link to="/marketplace/install" className="text-cyan-400 hover:underline">inspect it here</Link>.</li>
        </ul>
      </Section>
    </div>
  )
}
