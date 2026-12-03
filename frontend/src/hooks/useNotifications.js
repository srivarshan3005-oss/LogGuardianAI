import { useState, useEffect, useRef, useCallback } from 'react'
import { pollIncidents, diffNewNotifiableIncidents } from '../services/notificationService'

const POLL_INTERVAL_MS = 15000

export function useNotifications(enabled = true) {
  const [notifications, setNotifications] = useState([])
  const seenIds = useRef(new Set())
  const firstRun = useRef(true)

  const poll = useCallback(async () => {
    try {
      const incidents = await pollIncidents()

      // Don't spam notifications for the entire pre-existing incident backlog
      // on first load — only notify on incidents that appear *after* that.
      if (firstRun.current) {
        incidents.forEach((inc) => seenIds.current.add(inc.id))
        firstRun.current = false
        return
      }

      const fresh = diffNewNotifiableIncidents(seenIds.current, incidents)
      if (fresh.length) {
        fresh.forEach((inc) => seenIds.current.add(inc.id))
        setNotifications((prev) =>
          [
            ...fresh.map((inc) => ({
              id: inc.id,
              level: inc.severity,
              service: inc.service,
              message: `${inc.title} detected in ${inc.service}`,
              time: new Date(),
              read: false,
            })),
            ...prev,
          ].slice(0, 30)
        )
      }
    } catch {
      // Silently skip a failed poll — it'll try again next interval.
    }
  }, [])

  useEffect(() => {
    if (!enabled) return
    poll()
    const interval = setInterval(poll, POLL_INTERVAL_MS)
    return () => clearInterval(interval)
  }, [enabled, poll])

  const markAllRead = useCallback(() => {
    setNotifications((prev) => prev.map((n) => ({ ...n, read: true })))
  }, [])

  const unreadCount = notifications.filter((n) => !n.read).length

  return { notifications, unreadCount, markAllRead }
}
