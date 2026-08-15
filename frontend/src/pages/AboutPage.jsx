import { AlertTriangle, Sparkles, Boxes, Rocket, TrendingUp } from 'lucide-react'
import Card from '../components/Card'

const SECTIONS = [
  {
    title: 'The problem',
    icon: AlertTriangle,
    body: 'Production systems generate millions of log lines a day. When something breaks, engineers burn hours grepping through raw text to find the one line that explains what actually happened — often during an active outage, under pressure.',
  },
  {
    title: 'The solution',
    icon: Sparkles,
    body: 'LogGuardian AI automatically clusters errors into incidents, explains root cause and business impact in plain English, and generates the fix, runbook, and stakeholder communication — all grounded in the actual ingested logs.',
  },
  {
    title: 'Architecture',
    icon: Boxes,
    body: 'A React/Vite frontend talks to a FastAPI backend backed by SQLAlchemy. An AI layer (Claude, with a deterministic heuristic fallback) handles reasoning over log context, with results persisted to a knowledge base for reuse.',
  },
  {
    title: 'Innovation',
    icon: Rocket,
    body: 'Unlike traditional log viewers, every AI response here is grounded in the specific logs you ingested — not a generic troubleshooting guide. Similarity detection means the platform gets smarter with every incident it resolves.',
  },
  {
    title: 'Future scope',
    icon: TrendingUp,
    body: "Planned: real-time log streaming ingestion, multi-tenant RBAC, native PagerDuty/Opsgenie integration, and fine-tuned incident-classification models trained on each customer's own historical incidents.",
  },
]

export default function AboutPage() {
  return (
    <div className="max-w-3xl mx-auto space-y-5 slide-in">
      <Card className="p-6 text-center">
        <h1 className="text-xl font-bold text-white">LogGuardian AI</h1>
        <p className="text-sm text-slate-400 mt-1">Intelligent Incident Response & Log Analysis Platform</p>
      </Card>
      {SECTIONS.map((s) => {
        const Icon = s.icon
        return (
          <Card key={s.title} className="p-5">
            <div className="flex items-center gap-2 mb-2">
              <Icon size={16} className="text-cyan-400" />
              <p className="text-sm font-semibold text-slate-200">{s.title}</p>
            </div>
            <p className="text-sm text-slate-400 leading-relaxed">{s.body}</p>
          </Card>
        )
      })}
    </div>
  )
}
