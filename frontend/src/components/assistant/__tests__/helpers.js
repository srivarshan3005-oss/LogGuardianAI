import { vi } from 'vitest'

export const themeMock = () => ({ useTheme: () => ({ theme: 'dark', setTheme: vi.fn() }) })

export function mockClipboard() {
  const writeText = vi.fn().mockResolvedValue(undefined)
  Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
  return writeText
}
