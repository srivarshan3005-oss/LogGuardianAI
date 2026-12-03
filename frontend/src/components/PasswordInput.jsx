import { useState, forwardRef } from 'react'
import { Eye, EyeOff } from 'lucide-react'

/**
 * Drop-in replacement for <input type="password">, with a show/hide toggle.
 * All other props (value, onChange, onBlur, required, autoComplete, etc.)
 * pass straight through to the underlying <input>.
 */
const PasswordInput = forwardRef(function PasswordInput(
  { id, className = '', hasError = false, ...props },
  ref
) {
  const [visible, setVisible] = useState(false)

  const fieldClasses =
    className ||
    `w-full bg-white/5 border rounded-lg pl-3 pr-10 py-2.5 text-sm text-slate-200 focus:outline-none focus:ring-2 ${
      hasError ? 'border-red-500/50 focus:ring-red-500/40' : 'border-white/10 focus:ring-cyan-500/40'
    }`

  return (
    <div className="relative">
      <input ref={ref} id={id} type={visible ? 'text' : 'password'} className={fieldClasses} {...props} />
      <button
        type="button"
        onClick={() => setVisible((v) => !v)}
        aria-label={visible ? 'Hide password' : 'Show password'}
        tabIndex={-1}
        className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1 text-slate-500 hover:text-slate-300"
      >
        {visible ? <EyeOff size={15} /> : <Eye size={15} />}
      </button>
    </div>
  )
})

export default PasswordInput
