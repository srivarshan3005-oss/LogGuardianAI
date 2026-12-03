#!/usr/bin/env node
// Static WCAG 2.1 AA (1.4.3) guard for the Tailwind utility classes used with white text.
//
// Why this exists: axe-core in the real-browser E2E only sees the *current* pseudo-state. A button whose resting colour passes
// but whose `hover:` colour does not (e.g. text-white hover:bg-cyan-600 = 3.68:1) fails the E2E only when the pointer happens to
// be parked over it after a click, which makes the failure look flaky. This script checks resting AND hover backgrounds from
// the source, with no browser and no npm dependencies:   node scripts/check-contrast-classes.mjs
//
// Scope: it inspects every className/string literal that contains `text-white` together with a solid `bg-<colour>-<shade>`
// (or `hover:bg-...`) and fails when that background is below 4.5:1 against white. Translucent (`/NN`) backgrounds are ignored
// because their effective colour depends on the surface underneath; axe covers those in the browser.
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

// Tailwind v3/v4 sRGB equivalents for the shades the app uses (white text must reach 4.5:1 on these).
const PALETTE = {
  slate: { 400: '#94a3b8', 500: '#64748b', 600: '#475569', 700: '#334155' },
  red: { 400: '#f87171', 500: '#ef4444', 600: '#dc2626', 700: '#b91c1c', 800: '#991b1b' },
  amber: { 400: '#fbbf24', 500: '#f59e0b', 600: '#d97706', 700: '#b45309' },
  emerald: { 400: '#34d399', 500: '#10b981', 600: '#059669', 700: '#047857', 800: '#065f46' },
  cyan: { 400: '#22d3ee', 500: '#06b6d4', 600: '#0891b2', 700: '#0e7490', 800: '#155e75' },
  sky: { 500: '#0ea5e9', 600: '#0284c7', 700: '#0369a1' },
  blue: { 500: '#3b82f6', 600: '#2563eb', 700: '#1d4ed8' },
  indigo: { 500: '#6366f1', 600: '#4f46e5', 700: '#4338ca' },
  violet: { 500: '#8b5cf6', 600: '#7c3aed', 700: '#6d28d9' },
}

const channel = (v) => { const c = v / 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4 }
const luminance = (hex) => {
  const n = parseInt(hex.slice(1), 16)
  return 0.2126 * channel((n >> 16) & 255) + 0.7152 * channel((n >> 8) & 255) + 0.0722 * channel(n & 255)
}
export const contrastOnWhite = (hex) => 1.05 / (luminance(hex) + 0.05)

const root = join(fileURLToPath(new URL('.', import.meta.url)), '..', 'src')
const files = []
const walk = (dir) => {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) { if (name !== '__tests__') walk(p) } else if (/\.(jsx?|tsx?)$/.test(p) && !/\.test\./.test(p)) files.push(p)
  }
}
walk(root)

// A "class run" = a quoted/backticked literal. Cheap and sufficient: Tailwind classes are literal strings in this code base.
const literal = /(["'`])((?:\\.|(?!\1)[^\\])*)\1/gs
const bgToken = /(?:^|\s)((?:hover:|focus:|active:)?)bg-([a-z]+)-(\d{3})(?=\s|$)/g
const failures = []
for (const file of files) {
  const src = readFileSync(file, 'utf8')
  let m
  while ((m = literal.exec(src))) {
    const text = m[2]
    if (!/(^|\s)text-white(\s|$)/.test(text)) continue
    let t
    bgToken.lastIndex = 0
    while ((t = bgToken.exec(text))) {
      const [, state, colour, shade] = t
      const hex = PALETTE[colour]?.[shade]
      if (!hex) continue
      const ratio = contrastOnWhite(hex)
      if (ratio < 4.5) {
        const line = src.slice(0, m.index).split('\n').length
        failures.push(`${relative(join(root, '..'), file)}:${line}  text-white on ${state}bg-${colour}-${shade} = ${ratio.toFixed(2)}:1 (< 4.5)`)
      }
    }
  }
}

if (failures.length) {
  console.error(`FAIL: ${failures.length} white-text control(s) below WCAG AA:\n  ${failures.join('\n  ')}`)
  process.exit(1)
}
console.log(`OK: scanned ${files.length} source files; no text-white control has a resting or hover background below 4.5:1.`)
