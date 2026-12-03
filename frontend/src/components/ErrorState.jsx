import { AlertTriangle, RefreshCw } from 'lucide-react'
import Card from './Card'

export default function ErrorState({ message = 'Something went wrong.', onRetry }) {
  return (
    <Card className="p-8 text-center max-w-lg mx-auto">
      <AlertTriangle size={26} className="text-red-400 mx-auto mb-3" />
      <p className="text-sm text-slate-300 mb-4">{message}</p>
      {onRetry && (
        <button
          onClick={onRetry}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-xl border border-white/15 text-slate-300 text-sm font-medium hover:bg-white/5"
        >
          <RefreshCw size={14} /> Retry
        </button>
      )}
    </Card>
  )
}
