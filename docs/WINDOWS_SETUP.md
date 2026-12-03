

> **Verifying a Windows install end to end?** Follow [WINDOWS_VERIFICATION.md](WINDOWS_VERIFICATION.md) (one command: `.\verify-windows.ps1`).

## Optional capabilities (added in release pass 3)
```powershell
.\setup.ps1 -Dev -WithVoice -WithSiteBuilder   # local Whisper/Piper voice + Vite/React Website Builder toolchain
.\check-environment.ps1                        # reports each optional item honestly (never fakes a capability)
.\verify-project.ps1                           # also runs npm audit / pip-audit; set LG_LIVE_OLLAMA_URL + LG_LIVE_OLLAMA_MODEL for live Ollama tests
```
Native Windows limits: the **plugin sandbox is Linux-only** (use WSL2 to execute plugins; the app blocks, never runs unsandboxed), and the Website Builder's build-time network isolation is Linux-only.
These scripts were parse-checked and scanned for PowerShell-7-only syntax, and were executed under PowerShell 7 on Linux; they have **not** been run on Windows 11 / Windows PowerShell 5.1.
