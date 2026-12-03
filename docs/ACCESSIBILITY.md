# Accessibility status

Target: WCAG 2.1 AA, as far as automated tools can show. Automated checks find only part of real accessibility problems; this is **not** a conformance claim.

## What was checked
1. **jsdom + axe-core (unit tests):** every routable page, in its error state and its empty state (`AllPages.a11y.test.jsx`), plus populated states for Dashboard, System Health, Infrastructure, Data Analysis, Website Builder, Marketplace, Assistant. Colour contrast cannot be computed in jsdom and is excluded there.
2. **Real Firefox 161 + axe-core 4.14.1, including colour contrast** (`e2e/run_e2e.py`): 32 pages (3 public + 29 signed-in) in the default dark theme, plus populated states of Data Analysis (with AI explanation), Website Builder (with build result) and the Assistant with a conversation.
   Result at release: **0 violations on all of them.**

## Defects found and fixed in this pass
Unlabelled `<select>`s (Settings) and file input (Upload) · skipped heading levels (Infrastructure, Dashboard, Heatmap, Settings) · missing `<main>` on the sign-in/registration layout · nested `<main>` (Agent Tools) · no `h1` on many pages (the layout now supplies a visually hidden `h1`, hidden when a page has its own) ·
account button whose accessible name did not contain its visible text · low-contrast text (`slate-500` measured 3.1-3.9:1 and `slate-600` 1.9-2.5:1 on the dark surfaces; both now render as slate-400, 5.7-7.3:1, for every use) · white text on `cyan-600`/`emerald-600` buttons and `cyan-500` gradient buttons (3.6-3.8:1 measured; now 5.4:1 or better) · dark-red alert text on a dark surface.
Also removed the Google Fonts `@import` (a third-party request in a local-first app); the app uses installed Inter or the system UI font.

## Not verified / known gaps
* **Light theme: FAILS colour contrast** on all 7 pages sampled (the application is dark-first and the light palette was not reworked). Use the dark theme.
* Keyboard-only operation, focus order and visibility, focus traps in dialogs, 200 % zoom/reflow, mobile viewports, reduced motion, and **screen-reader behaviour were not tested.** Axe cannot judge text alternatives for charts or whether live regions announce at sensible times.
* Gradient and image backgrounds are reported by axe as "incomplete" (not decidable); the gradient buttons were fixed by inspection, other decorative gradients were not audited.
* Hover/focus-state colours are not checked by axe.
