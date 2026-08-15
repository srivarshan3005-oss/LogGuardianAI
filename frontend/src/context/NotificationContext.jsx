import { useNotifications as useNotificationsPoll } from '../hooks/useNotifications'
import { usePreferences } from '../hooks/usePreferences'
import { useAuth } from '../hooks/useAuth'
import { NotificationContext } from './notification-context'

export function NotificationProvider({ children }) {
  const { notificationsEnabled } = usePreferences()
  const { isAuthenticated } = useAuth()
  const value = useNotificationsPoll(notificationsEnabled && isAuthenticated)

  return <NotificationContext.Provider value={value}>{children}</NotificationContext.Provider>
}
