import { scorePassword, STRENGTH_LABELS, STRENGTH_COLORS } from '../utils/passwordStrength'

export default function PasswordStrengthMeter({ password }) {
  if (!password) return null

  const score = scorePassword(password)
  const label = STRENGTH_LABELS[score]
  const color = STRENGTH_COLORS[score]

  return (
    <div className="mt-1.5" aria-live="polite">
      <div className="flex gap-1">
        {[0, 1, 2, 3].map((i) => (
          <div
            key={i}
            className={`h-1 flex-1 rounded-full transition-colors ${i <= score - 1 ? color : 'bg-white/10'}`}
          />
        ))}
      </div>
      <p className="text-[11px] text-slate-500 mt-1">
        Password strength: <span className="text-slate-400 font-medium">{label}</span>
      </p>
    </div>
  )
}
