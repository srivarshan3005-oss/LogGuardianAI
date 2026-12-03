import { ShieldCheck, ShieldAlert, ShieldQuestion, Ban, Loader2, CircleDashed } from 'lucide-react'
import Card from '../Card'

const TONES = {
  good: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  bad: 'bg-red-500/15 text-red-300 border-red-500/30',
  warn: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  neutral: 'bg-slate-500/15 text-slate-300 border-slate-500/30',
}

export function Pill({ tone = 'neutral', children, title }) {
  return <span title={title} className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-semibold ${TONES[tone]}`}>{children}</span>
}

export function StatusPill({ status }) {
  const tone = status === 'enabled' || status === 'approved' || status === 'verified' ? 'good'
    : status === 'failed' || status === 'denied' || status === 'revoked' ? 'bad'
    : status === 'pending' || status === 'unavailable' ? 'warn' : 'neutral'
  return <Pill tone={tone}>{status}</Pill>
}

export function Section({ title, icon: Icon, children, action, id }) {
  const hid = id ? `${id}-h` : undefined
  return (
    <Card className="p-5" role="region" aria-labelledby={hid}>
      <div className="mb-3 flex items-center justify-between gap-3">
        <h2 id={hid} className="flex items-center gap-2 text-sm font-semibold text-slate-200">{Icon && <Icon size={16} className="text-cyan-400" aria-hidden="true" />}{title}</h2>
        {action}
      </div>
      {children}
    </Card>
  )
}

const CHECK_ICON = { pass: ShieldCheck, fail: ShieldAlert, unavailable: ShieldQuestion, not_evaluated: CircleDashed }
const CHECK_TONE = { pass: 'text-emerald-400', fail: 'text-red-400', unavailable: 'text-amber-400', not_evaluated: 'text-slate-500' }
const CHECK_TEXT = { pass: 'passed', fail: 'FAILED', unavailable: 'unavailable', not_evaluated: 'not evaluated' }

/** Renders exactly the verification stages the server reports; never infers a pass. */
export function VerificationChecks({ verification }) {
  if (!verification) return null
  return (
    <div>
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <StatusPill status={verification.status} />
        {verification.revoked && <Pill tone="bad">revoked</Pill>}
        {verification.code && <code className="text-xs text-slate-400">{verification.code}</code>}
      </div>
      {verification.message && <p role="alert" className="mb-2 text-sm text-red-300">{verification.message}</p>}
      <ul className="space-y-1" aria-label="Verification checks">
        {(verification.checks || []).map((c) => {
          const Icon = CHECK_ICON[c.status] || CircleDashed
          return (
            <li key={c.id} className="flex items-center gap-2 text-sm">
              <Icon size={14} className={CHECK_TONE[c.status]} aria-hidden="true" />
              <span className="text-slate-300">{c.label}</span>
              <span className={`text-xs ${CHECK_TONE[c.status]}`}>{CHECK_TEXT[c.status] || c.status}</span>
            </li>
          )
        })}
      </ul>
      {verification.status === 'verified' && (
        <dl className="mt-3 grid grid-cols-1 gap-x-4 gap-y-1 text-xs text-slate-400 sm:grid-cols-2">
          <div><dt className="inline text-slate-500">Publisher: </dt><dd className="inline">{verification.publisher_name || verification.publisher_id}</dd></div>
          <div><dt className="inline text-slate-500">Key ID: </dt><dd className="inline break-all">{verification.key_id}</dd></div>
          <div className="sm:col-span-2"><dt className="inline text-slate-500">Package SHA-256: </dt><dd className="inline break-all font-mono">{verification.package_sha256}</dd></div>
          <div><dt className="inline text-slate-500">Files: </dt><dd className="inline">{verification.file_count}</dd></div>
          <div><dt className="inline text-slate-500">Revocation checked: </dt><dd className="inline">{String(verification.revocation_checked)}</dd></div>
        </dl>
      )}
      {(verification.warnings || []).length > 0 && (
        <ul className="mt-2 list-disc pl-5 text-xs text-amber-300" aria-label="Verification warnings">{verification.warnings.map((w, i) => <li key={i}>{String(w)}</li>)}</ul>
      )}
    </div>
  )
}

/** Isolation-gate / runtime banner. Execution is BLOCKED unless the server reports a verified isolation boundary. */
export function GateBanner({ gate, blockedReason }) {
  if (blockedReason) {
    return (
      <div role="status" className="flex items-start gap-3 rounded-xl border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-200">
        <Ban size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
        <div><strong>Plugin runtime BLOCKED.</strong> {blockedReason} No plugin can be installed, enabled or executed.</div>
      </div>
    )
  }
  if (!gate) return null
  const ok = gate.isolation_verified
  return (
    <div role="status" className={`flex items-start gap-3 rounded-xl border p-3 text-sm ${ok ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-200' : 'border-amber-500/30 bg-amber-500/10 text-amber-200'}`}>
      {ok ? <ShieldCheck size={16} className="mt-0.5 shrink-0" aria-hidden="true" /> : <Ban size={16} className="mt-0.5 shrink-0" aria-hidden="true" />}
      <div>
        {ok ? <><strong>Isolation verified</strong> ({gate.backend}{gate.mode ? `, ${gate.mode}` : ''}). Enabled, verified plugins may run only inside this boundary.</>
          : <><strong>Execution BLOCKED.</strong> Isolation is not verified on this host{gate.reason ? `: ${gate.reason}` : '.'} Plugins can be reviewed but cannot run.</>}
      </div>
    </div>
  )
}

export function PermissionList({ permissions, selectable, selected, onToggle, selectedHosts, onToggleHost }) {
  if (!permissions?.length) return <p className="text-sm text-slate-500">This package declares no permissions.</p>
  return (
    <ul className="space-y-2" aria-label="Declared permissions">
      {permissions.map((p) => (
        <li key={p.name} className="rounded-lg border border-white/10 p-2.5">
          <div className="flex flex-wrap items-center gap-2">
            {selectable ? (
              <label className="flex items-center gap-2 text-sm text-slate-200">
                <input type="checkbox" checked={selected.includes(p.name)} onChange={() => onToggle(p.name)} />
                <code>{p.name}</code>
              </label>
            ) : <code className="text-sm text-slate-200">{p.name}</code>}
            {p.sensitive && <Pill tone="warn">sensitive</Pill>}
          </div>
          {p.reason && <p className="mt-1 text-xs text-slate-400">{p.reason}</p>}
          {p.hosts && (
            <ul className="mt-1 space-y-0.5 text-xs text-slate-400" aria-label={`Hosts for ${p.name}`}>
              {p.hosts.map((h) => (
                <li key={h}>
                  {selectable && selected.includes(p.name) && onToggleHost ? (
                    <label className="flex items-center gap-2"><input type="checkbox" checked={selectedHosts.includes(h)} onChange={() => onToggleHost(h)} /><code>{h}</code></label>
                  ) : <code>{h}</code>}
                </li>
              ))}
            </ul>
          )}
        </li>
      ))}
    </ul>
  )
}

export function Busy({ label = 'Working…' }) {
  return <span role="status" className="inline-flex items-center gap-2 text-sm text-slate-400"><Loader2 size={14} className="animate-spin" aria-hidden="true" />{label}</span>
}

export const btn = 'inline-flex items-center gap-1.5 rounded-lg border border-white/15 px-3 py-2 text-sm font-medium text-slate-200 hover:bg-white/5 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 disabled:cursor-not-allowed disabled:opacity-40'
export const btnPrimary = 'inline-flex items-center gap-1.5 rounded-lg bg-cyan-700 px-3 py-2 text-sm font-medium text-white hover:bg-cyan-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300 disabled:cursor-not-allowed disabled:opacity-40'
export const btnDanger = 'inline-flex items-center gap-1.5 rounded-lg bg-red-600 px-3 py-2 text-sm font-medium text-white hover:bg-red-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-red-300 disabled:cursor-not-allowed disabled:opacity-40'
export const inputCls = 'w-full rounded-lg border border-white/15 bg-transparent px-3 py-2 text-sm text-slate-200 outline-none focus:border-cyan-500/60'
