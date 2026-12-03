import { useEffect, useRef } from 'react'
import { useTheme } from '../../hooks/useTheme'

/** Accessible modal confirmation: focus moves in, Escape/backdrop cancel, Tab stays inside, focus returns on close. */
export default function ConfirmDialog({ open, title, message, confirmLabel = 'Delete', onConfirm, onCancel }) {
  const { theme } = useTheme()
  const cancelRef = useRef(null)
  const confirmRef = useRef(null)
  const returnFocus = useRef(null)

  useEffect(() => {
    if (!open) return undefined
    returnFocus.current = document.activeElement
    cancelRef.current?.focus()
    return () => returnFocus.current?.focus?.()
  }, [open])

  if (!open) return null

  function onKeyDown(e) {
    if (e.key === 'Escape') {
      e.stopPropagation()
      onCancel()
    } else if (e.key === 'Tab') {
      const order = [cancelRef.current, confirmRef.current]
      const idx = order.indexOf(document.activeElement)
      e.preventDefault()
      order[(idx + (e.shiftKey ? -1 : 1) + order.length) % order.length]?.focus()
    }
  }

  const dark = theme === 'dark'
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4" onKeyDown={onKeyDown}>
      <div className="absolute inset-0 bg-black/60" onClick={onCancel} aria-hidden="true" />
      <div
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="confirm-title"
        aria-describedby="confirm-message"
        className={`relative w-full max-w-sm rounded-2xl border p-5 shadow-2xl ${dark ? 'border-white/10 bg-[#111a2e] text-slate-100' : 'border-slate-200 bg-white text-slate-900'}`}
      >
        <h2 id="confirm-title" className="text-base font-semibold">{title}</h2>
        <p id="confirm-message" className={`mt-2 text-sm ${dark ? 'text-slate-400' : 'text-slate-600'}`}>{message}</p>
        <div className="mt-5 flex justify-end gap-2">
          <button ref={cancelRef} type="button" onClick={onCancel}
            className={`rounded-lg px-3 py-2 text-sm font-medium ${dark ? 'bg-white/10 hover:bg-white/15' : 'bg-slate-100 hover:bg-slate-200'}`}>
            Cancel
          </button>
          <button ref={confirmRef} type="button" onClick={onConfirm}
            className="rounded-lg bg-red-600 px-3 py-2 text-sm font-medium text-white hover:bg-red-700">
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  )
}
