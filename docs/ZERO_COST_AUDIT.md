# Zero-cost and open-source audit

The product follows a free-first policy, but no claim of unlimited free hosted inference or zero-cost production hosting is made.

| Capability / dependency | Classification | Notes |
|---|---|---|
| FastAPI, SQLAlchemy, Alembic, PyJWT | Free and open source | Self-hosted application dependencies |
| PostgreSQL | Free and open source | Requires operator-managed compute, storage and backups |
| Redis | Free and open source | Required shared store for production rate limiting; infrastructure has a cost if hosted |
| React, Vite, Axios | Free and open source | Browser application |
| Ollama | Free and open source; requires local hardware | Optional local inference; model RAM/VRAM requirements vary |
| OpenAI / Anthropic / Gemini APIs | Paid after provider quota or trial where offered | Disabled/unconfigured providers do not silently become available; operator keys and billing are provider-controlled |
| Search providers | Free tier with quotas or paid | Provider configuration and limits vary; no unlimited free search promise |
| OCR/Tesseract | Free and open source; requires local hardware | External Tesseract binary must be installed where OCR is used |
| Docker Engine/Desktop | Free under applicable terms; may require paid licensing for some organizational use | Check current vendor terms |
| Hosting, domain, storage, backups, TLS termination | Depends on provider | Production hosting is not guaranteed to cost ₹0 |

Core UI, repository metadata analysis, workflow validation and configured local services can operate without external AI inference. AI-generated responses, external research, hosted voice and image generation depend on configured providers or suitable local models.
