import { useState } from 'react'
import { PreferencesContext } from './preferences-context'

export function PreferencesProvider({ children }) {
  const [notificationsEnabled, setNotificationsEnabled] = useState(true)
  const [aiModel, setAiModel] = useState('claude-sonnet-5 (recommended)')
  const [language, setLanguage] = useState('English')

  return (
    <PreferencesContext.Provider
      value={{
        notificationsEnabled, setNotificationsEnabled,
        aiModel, setAiModel,
        language, setLanguage,
      }}
    >
      {children}
    </PreferencesContext.Provider>
  )
}
