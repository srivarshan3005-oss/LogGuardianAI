// Executes a BUILT page's JS bundle inside jsdom and reports the DOM before/after React renders.
// usage: node run_bundle.cjs <jsdom-module-path> <dist-dir> <page.html>
const fs = require('fs'), path = require('path')
const { JSDOM } = require(process.argv[2])
const dist = process.argv[3], page = process.argv[4]
const html = fs.readFileSync(path.join(dist, page), 'utf8')
const dom = new JSDOM(html, { runScripts: 'outside-only', url: 'http://localhost/' + page })
const norm = (s) => s.replace(/\s+/g, ' ').trim()
const before = norm(dom.window.document.body.textContent)
const src = dom.window.document.querySelector('script[src]').getAttribute('src')
const js = fs.readFileSync(path.join(dist, src), 'utf8')
const errors = []
dom.window.addEventListener('error', (e) => errors.push(String(e.message)))
try { dom.window.eval(js) } catch (e) { errors.push(String(e)) }
setTimeout(() => {
  const d = dom.window.document
  console.log(JSON.stringify({
    before, after: norm(d.body.textContent),
    scriptsInBody: d.body.querySelectorAll('script').length, h1: d.querySelectorAll('h1').length,
    navLinks: [...d.querySelectorAll('nav a')].map((a) => a.getAttribute('href')),
    current: [...d.querySelectorAll('nav a[aria-current="page"]')].map((a) => a.textContent),
    onerrorAttrs: d.querySelectorAll('[onerror],[onload]').length, errors,
  }))
}, 400)
