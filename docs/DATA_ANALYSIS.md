# Data Analysis

Upload CSV, TSV or XLSX (size, row-count and zip-bomb limits enforced). Everything numeric is **computed deterministically from your file**: typed column profiles, statistics, missing/duplicate/outlier/constant-column findings,
correlations, chart data, and a CSV export that neutralises spreadsheet-formula injection. No model is involved in any number.

## Optional AI explanation (`POST /api/v1/data-analysis/interpret`)
Returns the same analysis plus a plain-language explanation written by a model.
* **What the model receives:** column names, types, counts, missing counts, computed statistics, correlations, findings. **Never raw rows.** Example category values are sent only if you tick "Also send example category values". The response states what was sent (`sent_raw_rows`, `sent_value_samples`, `sent_column_names`).
* **Governance:** the organisation's AI policy applies exactly as for chat (external-AI consent, allowed providers). Credential-shaped strings are redacted before an external provider sees them. The redactor targets *credentials*, not other personal data: column names are sent as written, which is why a local model (Ollama) is the recommended choice for sensitive data.
* **Numbers cannot be silently invented:** every figure in the explanation is compared with the set of computed figures (exact or rounded to the quoted precision). Figures that cannot be traced - including percentages the model worked out itself - are returned in `grounding.unverified_figures` and shown to the user as a warning.
* **Prompt injection:** the summary is placed inside `<summary>` tags and the system prompt tells the model it is data. This reduces, but cannot eliminate, the risk; the model has no tools, so the worst outcome is misleading prose, which the grounding check and disclaimer address for numbers.
* No model available, blocked by policy, or provider error: the analysis is still returned with `interpretation.available=false` and a reason.

## Verified / not verified
PASSED: 36 backend tests (grounding logic with hand-checked cases, privacy of what is sent, policy, failure handling, audit without content) and a live test through a real Ollama server; 7 page tests; the flow in real Firefox.
Logic tests use a scripted provider. **NOT VERIFIED: the quality or usefulness of explanations from a real language model** (only a random-weight protocol-test model was available offline).
