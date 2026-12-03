import { describe, it, expect } from 'vitest'
import { ACCEPT_ATTR, ALLOWED_EXTENSIONS, MAX_FILE_BYTES, MAX_IMAGE_BYTES, extensionOf, formatBytes, validateFile } from '../attachments'

const f = (name, size = 100) => ({ name, size })

describe('attachment helpers', () => {
  it('extracts lower-cased extensions safely', () => {
    expect(extensionOf('Report.PDF')).toBe('.pdf')
    expect(extensionOf('archive.tar.gz')).toBe('.gz')
    expect(extensionOf('.gitignore')).toBe('')
    expect(extensionOf('noext')).toBe('')
    expect(extensionOf(undefined)).toBe('')
  })

  it('accepts every supported family', () => {
    for (const n of ['a.pdf', 'a.doc', 'a.docx', 'a.xls', 'a.xlsx', 'a.ppt', 'a.pptx', 'a.csv', 'a.zip', 'a.png', 'a.JPG', 'a.webp', 'a.tif', 'a.tiff', 'a.md', 'a.json', 'a.sql', 'a.py', 'a.java', 'a.ts', 'a.go', 'a.rs', 'a.html']) {
      expect(validateFile(f(n)), n).toBeNull()
    }
    expect(ACCEPT_ATTR.split(',')).toEqual(ALLOWED_EXTENSIONS)
  })

  it('accepts legacy Office formats and explains unsupported or missing extensions', () => {
    expect(validateFile(f('old.doc'))).toBeNull()
    expect(validateFile(f('old.xls'))).toBeNull()
    expect(validateFile(f('old.ppt'))).toBeNull()
    expect(validateFile(f('tool.exe'))).toMatch(/\.exe files aren't supported/)
    expect(validateFile(f('README'))).toMatch(/without an extension/)
  })

  it('enforces size limits and rejects empty files', () => {
    expect(validateFile(f('a.txt', 0))).toMatch(/empty/)
    expect(validateFile(f('a.txt', MAX_FILE_BYTES + 1))).toMatch(/at most 20 MB/)
    expect(validateFile(f('a.txt', MAX_FILE_BYTES))).toBeNull()
    expect(validateFile(f('a.png', MAX_IMAGE_BYTES + 1))).toMatch(/Images can be at most 5 MB/)
    expect(validateFile(f('a.png', MAX_IMAGE_BYTES))).toBeNull()
  })

  it('formats byte sizes for humans', () => {
    expect(formatBytes(512)).toBe('512 B')
    expect(formatBytes(2048)).toBe('2.0 KB')
    expect(formatBytes(20480)).toBe('20 KB')
    expect(formatBytes(5 * 1048576)).toBe('5.0 MB')
    expect(formatBytes(null)).toBe('')
  })
})
