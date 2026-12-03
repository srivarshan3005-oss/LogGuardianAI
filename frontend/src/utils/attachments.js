// Client-side checks for instant feedback. The SERVER is the authority (type sniffing, size and
// quota limits, extraction); these only avoid pointless uploads. Keep in sync with
// backend/app/services/file_intel/detect.py and the upload_* settings.
export const MAX_FILE_BYTES = 20 * 1024 * 1024
export const MAX_IMAGE_BYTES = 5 * 1024 * 1024
export const MAX_PER_MESSAGE = 5

const IMAGE_EXT = ['.png', '.jpg', '.jpeg', '.gif', '.webp', '.tif', '.tiff']
const DOC_EXT = ['.pdf', '.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx', '.csv', '.tsv', '.zip']
const TEXT_EXT = ['.txt', '.md', '.markdown', '.rst', '.log', '.json', '.xml', '.yaml', '.yml', '.toml', '.ini', '.cfg', '.conf', '.properties', '.sql', '.gradle']
const CODE_EXT = ['.py', '.java', '.js', '.jsx', '.mjs', '.ts', '.tsx', '.html', '.htm', '.css', '.scss', '.c', '.h', '.cpp', '.hpp', '.cc', '.cs', '.go', '.rs', '.php', '.rb', '.sh', '.bat', '.ps1', '.kt', '.swift', '.r', '.lua', '.vue', '.svelte', '.dart', '.scala', '.pl']
export const ALLOWED_EXTENSIONS = [...DOC_EXT, ...IMAGE_EXT, ...TEXT_EXT, ...CODE_EXT]
export const ACCEPT_ATTR = ALLOWED_EXTENSIONS.join(',')

export function extensionOf(name) {
  const i = (name || '').lastIndexOf('.')
  return i > 0 ? name.slice(i).toLowerCase() : ''
}

/** Returns an error message, or null when the file looks acceptable. */
export function validateFile(file) {
  const ext = extensionOf(file.name)
  if (!ext) return 'Files without an extension aren\'t supported.'
  if (!ALLOWED_EXTENSIONS.includes(ext)) return `${ext} files aren't supported.`
  if (file.size === 0) return 'The file is empty.'
  if (IMAGE_EXT.includes(ext) && file.size > MAX_IMAGE_BYTES) return `Images can be at most ${MAX_IMAGE_BYTES / 1048576} MB.`
  if (file.size > MAX_FILE_BYTES) return `Files can be at most ${MAX_FILE_BYTES / 1048576} MB.`
  return null
}

export function formatBytes(n) {
  if (n == null) return ''
  if (n < 1024) return `${n} B`
  if (n < 1048576) return `${(n / 1024).toFixed(n < 10240 ? 1 : 0)} KB`
  return `${(n / 1048576).toFixed(1)} MB`
}
