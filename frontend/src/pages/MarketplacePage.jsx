import { NavLink, Outlet, Route, Routes } from 'react-router-dom'
import { Store } from 'lucide-react'
import { useAsyncResource } from '../hooks/useAsyncResource'
import { getOverview, errorText, isRuntimeBlocked } from '../services/marketplaceService'
import { GateBanner } from '../components/marketplace/shared'
import MarketplaceHome from './marketplace/MarketplaceHome'
import CatalogueDetail from './marketplace/CatalogueDetail'
import InstallPackage from './marketplace/InstallPackage'
import Requests from './marketplace/Requests'
import Installed from './marketplace/Installed'
import PluginDetail from './marketplace/PluginDetail'
import SecurityAudit from './marketplace/SecurityAudit'

function Layout() {
  const { data: overview, error, loading, reload } = useAsyncResource(getOverview, [])
  const blocked = isRuntimeBlocked(error) ? errorText(error) : ''
  const canAdmin = !!overview?.viewer?.can_administer
  const tab = ({ isActive }) =>
    `whitespace-nowrap rounded-lg px-3 py-2 text-sm font-medium focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 ${isActive ? 'bg-cyan-600/20 text-cyan-300' : 'text-slate-400 hover:bg-white/5'}`
  const ctx = { overview, error, loading, blocked, canAdmin, reloadOverview: reload }
  return (
    <div className="mx-auto max-w-6xl space-y-4 p-4 sm:p-6">
      <header>
        <h1 className="flex items-center gap-2 text-xl font-semibold text-slate-100"><Store size={20} className="text-cyan-400" aria-hidden="true" />Plugin marketplace</h1>
        <p className="mt-1 text-sm text-slate-400">Signed plugin packages are verified (integrity, signature, trust, revocation) before they can be requested or installed. Catalogue entries are descriptions only.</p>
      </header>
      <GateBanner gate={overview?.isolation_gate} blockedReason={blocked} />
      <nav aria-label="Marketplace sections" className="flex gap-1 overflow-x-auto border-b border-white/10 pb-2">
        <NavLink to="/marketplace" end className={tab}>Browse</NavLink>
        <NavLink to="/marketplace/install" className={tab}>Install a package</NavLink>
        <NavLink to="/marketplace/requests" className={tab}>Requests{overview?.pending_requests ? ` (${overview.pending_requests})` : ''}</NavLink>
        <NavLink to="/marketplace/installed" className={tab}>Installed{overview ? ` (${overview.installed.length})` : ''}</NavLink>
        {canAdmin && <NavLink to="/marketplace/security" className={tab}>Security &amp; audit</NavLink>}
      </nav>
      <Outlet context={ctx} />
    </div>
  )
}

export default function MarketplacePage() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<MarketplaceHome />} />
        <Route path="catalogue/:id" element={<CatalogueDetail />} />
        <Route path="install" element={<InstallPackage />} />
        <Route path="requests" element={<Requests />} />
        <Route path="installed" element={<Installed />} />
        <Route path="installed/:pluginId" element={<PluginDetail />} />
        <Route path="security" element={<SecurityAudit />} />
        <Route path="*" element={<p className="text-sm text-slate-400">Unknown marketplace page.</p>} />
      </Route>
    </Routes>
  )
}
