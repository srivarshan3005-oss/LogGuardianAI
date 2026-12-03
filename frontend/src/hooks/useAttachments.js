import { useCallback, useEffect, useRef, useState } from 'react'
import { deleteAttachment, uploadAttachment } from '../services/chatService'
import { MAX_PER_MESSAGE, validateFile } from '../utils/attachments'

let seq = 0

/**
 * Pending (not yet sent) attachments for the composer. Each item:
 *   { localId, name, size, status: 'uploading'|'ready'|'error', progress, attachment, error }
 * `ensureConversation()` must resolve to a conversation id (creating one if needed).
 * Uploads run in parallel; removing an item aborts its upload or deletes the stored file.
 */
export function useAttachments({ ensureConversation }) {
  const [items, setItems] = useState([])
  const itemsRef = useRef([])
  itemsRef.current = items
  const controllers = useRef(new Map())

  const patch = useCallback((localId, changes) => {
    setItems((prev) => prev.map((i) => (i.localId === localId ? { ...i, ...changes } : i)))
  }, [])

  const upload = useCallback(
    async (localId, file) => {
      const controller = new AbortController()
      controllers.current.set(localId, controller)
      try {
        const convId = await ensureConversation()
        if (!convId) {
          patch(localId, { status: 'error', error: 'Could not start a conversation for this file.' })
          return
        }
        const attachment = await uploadAttachment(convId, file, {
          signal: controller.signal,
          onProgress: (p) => patch(localId, { progress: p }),
        })
        patch(localId, { status: 'ready', progress: 1, attachment })
      } catch (err) {
        if (controller.signal.aborted) return
        patch(localId, { status: 'error', error: err?.message || 'Upload failed.' })
      } finally {
        controllers.current.delete(localId)
      }
    },
    [ensureConversation, patch],
  )

  const addFiles = useCallback(
    (fileList) => {
      const files = Array.from(fileList || [])
      if (!files.length) return
      let slots = MAX_PER_MESSAGE - itemsRef.current.filter((i) => i.status !== 'error').length
      const added = []
      const toUpload = []
      for (const file of files) {
        const localId = `up-${++seq}`
        const problem = validateFile(file) || (slots <= 0 ? `You can attach at most ${MAX_PER_MESSAGE} files to one message.` : null)
        if (problem) {
          added.push({ localId, name: file.name, size: file.size, status: 'error', progress: 0, attachment: null, error: problem })
        } else {
          slots -= 1
          added.push({ localId, name: file.name, size: file.size, status: 'uploading', progress: 0, attachment: null, error: null })
          toUpload.push([localId, file])
        }
      }
      setItems((prev) => [...prev, ...added])
      toUpload.forEach(([localId, file]) => upload(localId, file))
    },
    [upload],
  )

  const remove = useCallback((localId) => {
    const item = itemsRef.current.find((i) => i.localId === localId)
    controllers.current.get(localId)?.abort()
    setItems((prev) => prev.filter((i) => i.localId !== localId))
    if (item?.attachment) deleteAttachment(item.attachment.id).catch(() => {})
  }, [])

  /** After a successful send the files belong to the message: just forget them locally. */
  const clear = useCallback(() => setItems([]), [])

  /** Abandoning the draft (new/other conversation): abort uploads and delete unsent stored files. */
  const discard = useCallback(() => {
    controllers.current.forEach((c) => c.abort())
    controllers.current.clear()
    itemsRef.current.forEach((i) => i.attachment && deleteAttachment(i.attachment.id).catch(() => {}))
    setItems([])
  }, [])

  useEffect(() => {
    const live = controllers.current
    return () => live.forEach((c) => c.abort())
  }, [])

  return {
    items,
    addFiles,
    remove,
    clear,
    discard,
    uploading: items.some((i) => i.status === 'uploading'),
    ready: items.filter((i) => i.status === 'ready').map((i) => i.attachment),
  }
}
