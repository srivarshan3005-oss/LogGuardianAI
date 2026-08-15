import { useContext } from 'react'
import { PreferencesContext } from '../context/preferences-context'

export function usePreferences() {
  const ctx = useContext(PreferencesContext)
  if (!ctx) throw new Error('usePreferences must be used within a PreferencesProvider')
  return ctx
}
