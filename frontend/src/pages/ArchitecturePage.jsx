import { ChevronDown } from 'lucide-react'
import Card from '../components/Card'

function ArchBox({ title, items, accent }) {
  const accentMap = {
    cyan: 'border-cyan-500/30 bg-cyan-500/5',
    violet: 'border-violet-500/30 bg-violet-500/5',
    emerald: 'border-emerald-500/30 bg-emerald-500/5',
    amber: 'border-amber-500/30 bg-amber-500/5',
  }
  return (
    <div className={`rounded-2xl border ${accentMap[accent]} p-4 w-full`}>
      <p className="text-xs font-bold text-slate-200 uppercase tracking-wide mb-2">{title}</p>
      <ul className="space-y-1">
        {items.map((i) => <li key={i} className="text-xs text-slate-400">{i}</li>)}
      </ul>
    </div>
  )
}

export default function ArchitecturePage() {
  return (
    <div className="space-y-6 slide-in max-w-4xl mx-auto">
      <Card className="p-6">
        <p className="text-xs font-semibold text-slate-400 uppercase tracking-wide mb-1">System architecture</p>
        <p className="text-sm text-slate-500 mb-6">How data flows from raw logs to an AI-explained, actionable incident.</p>

        <div className="flex flex-col items-center gap-2">
          <ArchBox title="Frontend" accent="cyan" items={['React 19 + Vite', 'Tailwind CSS', 'React Router + Context API', 'Axios + Recharts']} />
          <ChevronDown size={18} className="text-slate-600" />
          <ArchBox title="Backend API" accent="violet" items={['FastAPI (Python)', 'JWT authentication', 'SQLAlchemy ORM', 'REST endpoints for logs, incidents, reports']} />
          <ChevronDown size={18} className="text-slate-600" />
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 w-full">
            <ArchBox title="AI layer" accent="amber" items={['Claude API (server-side)', 'Deterministic heuristic fallback', 'Root cause + runbook generation', 'Similarity matching engine']} />
            <ArchBox title="Database" accent="emerald" items={['SQLite (dev) / Postgres (prod)', 'Logs, incidents, knowledge base tables', 'Indexed by service + severity + timestamp']} />
          </div>
        </div>
      </Card>

      <Card className="p-6">
        <p className="text-xs font-semibold text-slate-400 uppercase tracking-wide mb-4">Request lifecycle</p>
        <div className="space-y-3">
          {[
            'The React frontend authenticates via JWT and calls the FastAPI backend for every data operation.',
            'Logs are ingested via upload endpoints and normalized into structured entries in the database.',
            'The clustering engine groups related error entries into incidents by service and time proximity.',
            'Each incident is sent to the AI layer with strict JSON-schema prompting for root cause, fix, and confidence.',
            'Results are cached and fed into the knowledge base, enabling future similarity matching with no extra AI calls.',
          ].map((step, i) => (
            <div key={i} className="flex gap-3">
              <span className="w-6 h-6 rounded-full bg-cyan-500/10 text-cyan-400 text-xs font-bold flex items-center justify-center shrink-0">{i + 1}</span>
              <p className="text-sm text-slate-300">{step}</p>
            </div>
          ))}
        </div>
      </Card>
    </div>
  )
}
