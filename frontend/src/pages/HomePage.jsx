import { useNavigate } from 'react-router-dom'
import {
  Sparkles, MessageSquare, GitBranch, Grid3x3, BookOpen, MessageCircle,
  Rocket, CheckCircle2,
} from 'lucide-react'
import Card from '../components/Card'

const FEATURES = [
  { icon: Sparkles, title: 'AI root cause analysis', desc: 'Every incident gets an AI-generated root cause, business impact, confidence score, and suggested fix in seconds.' },
  { icon: MessageSquare, title: 'AI incident copilot', desc: 'Ask plain-English questions about your logs and get grounded, specific answers instantly.' },
  { icon: GitBranch, title: 'Visual incident timelines', desc: 'See exactly how a failure cascaded from first warning to crash.' },
  { icon: Grid3x3, title: 'Service & category heatmaps', desc: 'Spot which services and categories fail most, and when.' },
  { icon: BookOpen, title: 'Self-learning knowledge base', desc: 'Every resolved incident strengthens future AI similarity matching.' },
  { icon: MessageCircle, title: 'One-click communication', desc: 'Generate Slack, Teams, Discord, email, GitHub, and Jira updates instantly.' },
]

const WORKFLOW = [
  { step: '1', title: 'Ingest', desc: 'Upload logs or stream them in — .log, .txt, .json, or paste directly.' },
  { step: '2', title: 'Detect', desc: 'LogGuardian clusters errors into incidents automatically.' },
  { step: '3', title: 'Analyze', desc: 'Claude explains root cause, impact, and the fix — with confidence.' },
  { step: '4', title: 'Resolve', desc: 'Runbooks, comms, and reports ship in one click.' },
]

const STATS = [
  { value: '10M+', label: 'Log lines processed' },
  { value: '94%', label: 'Root cause accuracy' },
  { value: '3.2s', label: 'Avg. analysis time' },
  { value: '60%', label: 'Faster MTTR' },
]

const FAQS = [
  { q: 'Does LogGuardian replace my existing monitoring stack?', a: 'No — it sits alongside tools like Datadog or Splunk and adds an AI reasoning layer on top of the logs you already collect.' },
  { q: 'Can it work with proprietary log formats?', a: 'Yes. The parser extracts severity, service, and message from most structured and semi-structured log formats out of the box.' },
  { q: 'Is my log data used to train external models?', a: 'No. Log context is sent only to power the specific analysis or chat response you request.' },
]

export default function HomePage() {
  const navigate = useNavigate()

  return (
    <div className="space-y-16 slide-in max-w-6xl mx-auto pb-10">
      <section className="text-center pt-8">
        <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full border border-cyan-500/30 bg-cyan-500/10 text-cyan-300 text-xs font-medium mb-6">
          <Sparkles size={12} /> AI-powered incident response
        </div>
        <h1 className="text-4xl md:text-5xl font-extrabold text-white tracking-tight leading-tight">
          Transforming thousands of log lines<br className="hidden md:block" /> into actionable insight — in seconds.
        </h1>
        <p className="text-slate-400 mt-5 max-w-2xl mx-auto text-base">
          LogGuardian AI is an intelligent incident response and log analysis platform that finds the needle in your
          log haystack, explains why it broke, and tells you exactly how to fix it.
        </p>
        <div className="flex items-center justify-center gap-3 mt-8">
          <button onClick={() => navigate('/dashboard')} className="px-6 py-3 rounded-xl bg-gradient-to-r from-cyan-700 to-indigo-700 text-white text-sm font-semibold hover:opacity-90 flex items-center gap-2">
            <Rocket size={16} /> Enter dashboard
          </button>
          <button onClick={() => navigate('/dashboard')} className="px-6 py-3 rounded-xl border border-white/15 text-slate-300 text-sm font-medium hover:bg-white/5">
            See it in action
          </button>
        </div>
      </section>

      <section className="grid grid-cols-2 md:grid-cols-4 gap-4">
        {STATS.map((s) => (
          <Card key={s.label} className="p-5 text-center">
            <p className="text-2xl font-bold text-white">{s.value}</p>
            <p className="text-xs text-slate-500 mt-1">{s.label}</p>
          </Card>
        ))}
      </section>

      <section>
        <h2 className="text-xs font-bold text-cyan-400 uppercase tracking-widest text-center mb-2">Features</h2>
        <p className="text-center text-slate-200 font-semibold text-xl mb-8">Everything an on-call engineer needs, in one place</p>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
          {FEATURES.map((f) => {
            const Icon = f.icon
            return (
              <Card key={f.title} className="p-5">
                <div className="w-10 h-10 rounded-xl bg-cyan-500/10 flex items-center justify-center mb-3">
                  <Icon size={18} className="text-cyan-400" />
                </div>
                <p className="text-sm font-semibold text-slate-200 mb-1">{f.title}</p>
                <p className="text-xs text-slate-400 leading-relaxed">{f.desc}</p>
              </Card>
            )
          })}
        </div>
      </section>

      <section>
        <h2 className="text-xs font-bold text-cyan-400 uppercase tracking-widest text-center mb-2">Workflow</h2>
        <p className="text-center text-slate-200 font-semibold text-xl mb-8">From raw logs to resolution</p>
        <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
          {WORKFLOW.map((w) => (
            <Card key={w.step} className="p-5 relative">
              <span className="text-3xl font-extrabold text-white/10 absolute top-3 right-4">{w.step}</span>
              <p className="text-sm font-semibold text-slate-200 mb-1">{w.title}</p>
              <p className="text-xs text-slate-400 leading-relaxed">{w.desc}</p>
            </Card>
          ))}
        </div>
      </section>

      <section className="grid grid-cols-1 md:grid-cols-2 gap-6 items-center">
        <Card className="p-6">
          <p className="text-xs font-semibold text-emerald-400 uppercase tracking-wide mb-3">Why teams switch</p>
          <ul className="space-y-2.5 text-sm text-slate-300">
            <li className="flex gap-2"><CheckCircle2 size={16} className="text-emerald-400 shrink-0 mt-0.5" /> Cuts mean-time-to-resolution by surfacing root cause instantly</li>
            <li className="flex gap-2"><CheckCircle2 size={16} className="text-emerald-400 shrink-0 mt-0.5" /> Turns every resolved incident into reusable institutional knowledge</li>
            <li className="flex gap-2"><CheckCircle2 size={16} className="text-emerald-400 shrink-0 mt-0.5" /> Removes the busywork of writing incident comms by hand</li>
            <li className="flex gap-2"><CheckCircle2 size={16} className="text-emerald-400 shrink-0 mt-0.5" /> Gives execs a clean, jargon-free summary without paging an engineer</li>
          </ul>
        </Card>
        <Card className="p-6">
          <p className="text-xs font-semibold text-violet-400 uppercase tracking-wide mb-3">Pricing (demo)</p>
          <div className="space-y-3">
            {[
              { tier: 'Team', price: '$0', desc: 'Up to 3 services, 7-day log retention' },
              { tier: 'Business', price: '$249/mo', desc: 'Unlimited services, 90-day retention, comms center' },
              { tier: 'Enterprise', price: 'Custom', desc: 'SSO, on-prem, dedicated AI capacity' },
            ].map((p) => (
              <div key={p.tier} className="flex items-center justify-between p-3 rounded-xl border border-white/10">
                <div>
                  <p className="text-sm font-semibold text-slate-200">{p.tier}</p>
                  <p className="text-xs text-slate-500">{p.desc}</p>
                </div>
                <p className="text-sm font-bold text-cyan-400">{p.price}</p>
              </div>
            ))}
          </div>
        </Card>
      </section>

      <section className="max-w-2xl mx-auto w-full">
        <h2 className="text-xs font-bold text-cyan-400 uppercase tracking-widest text-center mb-2">FAQ</h2>
        <p className="text-center text-slate-200 font-semibold text-xl mb-6">Common questions</p>
        <div className="space-y-3">
          {FAQS.map((f) => (
            <Card key={f.q} className="p-4">
              <p className="text-sm font-semibold text-slate-200 mb-1">{f.q}</p>
              <p className="text-xs text-slate-400 leading-relaxed">{f.a}</p>
            </Card>
          ))}
        </div>
      </section>

      <section className="text-center border-t border-white/10 pt-8">
        <p className="text-sm text-slate-400 mb-1">Questions about deploying LogGuardian AI?</p>
        <p className="text-sm text-cyan-400">hello@logguardian.ai</p>
        <p className="text-[11px] text-slate-600 mt-6">© {new Date().getFullYear()} LogGuardian AI.</p>
      </section>
    </div>
  )
}
