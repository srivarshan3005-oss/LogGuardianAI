// Mirrors the backend's USERNAME_RE / EMAIL_RE in backend/app/routers/auth.py —
// keep both in sync if the rule ever changes.
export const USERNAME_RE = /^[a-zA-Z0-9_.-]{3,32}$/
export const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/

export function isValidUsername(username) {
  return USERNAME_RE.test(username)
}

export function isValidEmail(email) {
  return EMAIL_RE.test(email)
}
