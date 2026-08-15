import { Loader2 } from 'lucide-react'

export default function LoadingState({ label = 'Loading...' }) {
  return (
    <div className="flex items-center justify-center gap-2 text-slate-400 text-sm py-12">
      <Loader2 size={16} className="animate-spin" />
      {label}
    </div>
  )
}
