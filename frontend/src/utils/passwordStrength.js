/**
 * Scores a password 0-4 and returns a matching label/color, mirroring the
 * server-side rule in backend/app/security.py::validate_password_strength
 * (min 8 chars, upper, lower, digit) plus extra credit for length and symbols.
 */
export function scorePassword(password) {
  if (!password) return 0

  let score = 0
  if (password.length >= 8) score += 1
  if (password.length >= 12) score += 1
  if (/[a-z]/.test(password) && /[A-Z]/.test(password)) score += 1
  if (/\d/.test(password)) score += 1
  if (/[^a-zA-Z0-9]/.test(password)) score += 1

  return Math.min(score, 4)
}

export const STRENGTH_LABELS = ['Very weak', 'Weak', 'Fair', 'Strong', 'Very strong']
export const STRENGTH_COLORS = ['bg-red-500', 'bg-orange-500', 'bg-amber-400', 'bg-emerald-500', 'bg-emerald-400']

/**
 * Matches the backend's validate_password_strength exactly, so the frontend
 * can reject an obviously-too-weak password before making a network call.
 */
export function getPasswordRequirementError(password) {
  if (password.length < 8) return 'Password must be at least 8 characters.'
  if (!/[a-z]/.test(password)) return 'Password must include at least one lowercase letter.'
  if (!/[A-Z]/.test(password)) return 'Password must include at least one uppercase letter.'
  if (!/\d/.test(password)) return 'Password must include at least one number.'
  return null
}
