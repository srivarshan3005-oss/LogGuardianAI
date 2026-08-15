import { useState, useCallback } from 'react'
import { CheckCircle2, XCircle, Info, X } from 'lucide-react'
import { ToastContext } from './toast-context'

let idCounter = 0

export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([])

  const dismiss = useCallback((id) => {
    setToasts((prev) => prev.filter((t) => t.id !== id))
  }, [])

  const push = useCallback((message, type = 'info', duration = 4000) => {
    const id = ++idCounter
    setToasts((prev) => [...prev, { id, message, type }])
    if (duration > 0) {
      setTimeout(() => dismiss(id), duration)
    }
    return id
  }, [dismiss])

  const api = {
    success: (msg, duration) => push(msg, 'success', duration),
    error: (msg, duration) => push(msg, 'error', duration ?? 6000),
    info: (msg, duration) => push(msg, 'info', duration),
    dismiss,
  }

  return (
    <ToastContext.Provider value={api}>
      {children}
      <div className="fixed bottom-4 right-4 z-[100] space-y-2 w-80 max-w-[calc(100vw-2rem)]">
        {toasts.map((t) => (
          <ToastItem key={t.id} toast={t} onDismiss={() => dismiss(t.id)} />
        ))}
      </div>
    </ToastContext.Provider>
  )
}

function ToastItem({ toast, onDismiss }) {
  const styles = {
    success: { icon: CheckCircle2, classes: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300' },
    error: { icon: XCircle, classes: 'border-red-500/30 bg-red-500/10 text-red-300' },
    info: { icon: Info, classes: 'border-cyan-500/30 bg-cyan-500/10 text-cyan-300' },
  }[toast.type]
  const Icon = styles.icon

  return (
    <div className={`slide-in flex items-start gap-2.5 rounded-2xl border backdrop-blur-xl px-4 py-3 shadow-2xl bg-[#0B1220] ${styles.classes}`}>
      <Icon size={16} className="shrink-0 mt-0.5" />
      <p className="text-xs flex-1 leading-snug">{toast.message}</p>
      <button onClick={onDismiss} aria-label="Dismiss notification" className="text-slate-500 hover:text-slate-300">
        <X size={14} />
      </button>
    </div>
  )
}
