# End-to-end browser run (real Firefox, real stack)

`run_e2e.py` starts PostgreSQL migrations, the bootstrap admin, the backend and the **built** frontend, then drives a real headless Firefox through the UI. No mocks.
It checks: anonymous redirect, wrong/right password, all 32 routes (error-boundary absence and axe-core **with colour contrast**), data analysis (+ AI explanation), website builder (real Vite build),
assistant chat streamed from Ollama, local read-aloud, and an informational light-theme sweep. It writes `reports/e2e-report.json` and exits non-zero on any FAILED step. Rate limiting is disabled for the run.

Requirements: PostgreSQL (postgres / `logguardian_dev`), Node, `cd frontend && npm ci && npm run build`, `pip install selenium`, Firefox and geckodriver.
Optional: `--ollama-model <model>` (a model already pulled; omit and the Ollama steps are SKIPPED), the voice engines and site toolchain (missing pieces are SKIPPED).

```bash
python e2e/run_e2e.py --firefox /path/to/firefox --geckodriver /path/to/geckodriver --ollama-model llama3.2
```
Firefox + geckodriver without admin rights: `micromamba create -p ./ff -c conda-forge firefox geckodriver`.
