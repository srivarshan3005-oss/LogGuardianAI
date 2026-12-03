import { Sparkles } from 'lucide-react'

const STARTERS = [
  'Explain how HTTPS works, step by step.',
  'Write a Python function that merges overlapping intervals, with tests.',
  'Help me prepare for a networking exam: quiz me on the OSI model.',
  'Summarise the pros and cons of microservices vs a monolith.',
]

export default function EmptyChat({ onPick, providerWarning }) {
  return (
    <div className="mx-auto flex h-full max-w-2xl flex-col items-center justify-center px-4 text-center">
      <div className="mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-gradient-to-br from-cyan-400 to-indigo-600 text-white"><Sparkles size={28} aria-hidden="true" /></div>
      <h2 className="text-2xl font-bold">How can I help?</h2>
      <p className="mt-2 text-sm text-slate-500">Ask anything, or attach files (PDF, Word, Excel, PowerPoint, CSV, ZIP projects, code, images) and ask about them. It cannot browse the web or run code yet.</p>
      {providerWarning && <p role="alert" className="mt-4 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-sm text-amber-400">{providerWarning}</p>}
      <div className="mt-6 grid w-full gap-2 sm:grid-cols-2">
        {STARTERS.map((s) => (
          <button key={s} type="button" onClick={() => onPick(s)}
            className="rounded-xl border border-white/10 px-3 py-2.5 text-left text-sm text-slate-400 hover:bg-slate-500/10 hover:text-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400">
            {s}
          </button>
        ))}
      </div>
    </div>
  )
}
