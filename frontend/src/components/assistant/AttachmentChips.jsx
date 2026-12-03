import { AlertTriangle, FileArchive, FileCode, FileImage, FileSpreadsheet, FileText, Loader2, Presentation, X } from 'lucide-react'
import { extensionOf, formatBytes } from '../../utils/attachments'

const KIND_ICON = { image: FileImage, zip: FileArchive, code: FileCode, xlsx: FileSpreadsheet, csv: FileSpreadsheet, pptx: Presentation }

function iconFor(kind, name) {
  if (KIND_ICON[kind]) return KIND_ICON[kind]
  const ext = extensionOf(name)
  if (['.png', '.jpg', '.jpeg', '.gif', '.webp'].includes(ext)) return FileImage
  if (ext === '.zip') return FileArchive
  return FileText
}

/**
 * Chips for pending uploads (`items` from useAttachments) or for the files of a sent message
 * (`files`: [{id, filename, kind, size_bytes}]). Clicking a ready/sent chip opens the preview.
 */
export default function AttachmentChips({ items, files, onRemove, onOpen }) {
  const rows = items
    ? items.map((i) => ({
        key: i.localId, name: i.name, kind: i.attachment?.kind, size: i.size, status: i.status, progress: i.progress,
        error: i.error, warnings: i.attachment?.warnings?.length || 0, id: i.attachment?.id, remove: () => onRemove?.(i.localId),
      }))
    : (files || []).map((f) => ({ key: f.id, name: f.filename, kind: f.kind, size: f.size_bytes, status: 'ready', id: f.id, warnings: 0 }))
  if (!rows.length) return null

  return (
    <ul className="flex flex-wrap gap-2" aria-label="Attached files">
      {rows.map((r) => {
        const Icon = iconFor(r.kind, r.name)
        const clickable = r.status === 'ready' && r.id && onOpen
        const body = (
          <>
            {r.status === 'uploading' ? <Loader2 size={14} className="shrink-0 animate-spin" aria-hidden="true" />
              : r.status === 'error' ? <AlertTriangle size={14} className="shrink-0 text-red-400" aria-hidden="true" />
              : <Icon size={14} className="shrink-0 text-cyan-400" aria-hidden="true" />}
            <span className="max-w-[12rem] truncate">{r.name}</span>
            <span className="text-slate-500">{r.status === 'uploading' ? `${Math.round((r.progress || 0) * 100)}%` : formatBytes(r.size)}</span>
            {r.warnings > 0 && <AlertTriangle size={12} className="text-amber-400" aria-label={`${r.warnings} warning${r.warnings > 1 ? 's' : ''}`} />}
          </>
        )
        return (
          <li key={r.key} className={`flex items-center gap-1 rounded-lg border px-2 py-1 text-xs ${r.status === 'error' ? 'border-red-500/40 bg-red-500/10' : 'border-white/15 bg-slate-500/10'}`}>
            {clickable ? (
              <button type="button" onClick={() => onOpen(r.id, r.name)} aria-label={`View ${r.name}`}
                className="flex items-center gap-1.5 rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400">{body}</button>
            ) : (
              <span className="flex items-center gap-1.5">{body}</span>
            )}
            {r.status === 'error' && <span role="alert" className="max-w-[16rem] text-red-300">{r.error}</span>}
            {r.remove && (
              <button type="button" onClick={r.remove} aria-label={r.status === 'error' ? `Dismiss ${r.name}` : `Remove ${r.name}`}
                className="ml-1 rounded p-0.5 text-slate-500 hover:bg-slate-500/20 hover:text-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400">
                <X size={12} aria-hidden="true" />
              </button>
            )}
          </li>
        )
      })}
    </ul>
  )
}
