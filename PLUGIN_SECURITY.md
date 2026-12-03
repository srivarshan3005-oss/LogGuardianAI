# Plugin Security

Metadata catalogue (`/api/v1/plugins`) policy: it never executes code. Only administrator-authenticated users may register metadata, and registrations are scoped by organization. Enabling any plugin is rejected with HTTP 409. Catalogue metadata is not a trust certification.

Future runtime work must use an externally enforced sandbox (separate process/container, restricted filesystem, no inherited secrets, deny-by-default network, resource quotas, hard timeout), and independently validate its boundary. Do not replace the fail-closed policy with in-process Python imports or shell execution.

---

## Package authenticity foundation (added)

Signed packages (`.lgpkg`) with Ed25519 signatures, SHA-256 integrity manifests, hardened archive handling, a local
trust store with key rotation, and signed revocation lists are implemented in `backend/app/plugins/`.
See **PLUGIN_SIGNING_AND_REVOCATION.md**. This establishes *who published a package and that it is unmodified*.
It does **not** establish that the package's code is safe to run. Third-party plugin execution remains disabled
(HTTP 409) on the metadata catalogue. Executable signed packages are handled only by the separate runtime
(`/api/v1/plugin-runtime`, off by default), which refuses to run anything unless an isolation self-test passes on the
current host. See **PLUGIN_RUNTIME_ARCHITECTURE.md**.


## Marketplace UI security properties (Step 3)

The React marketplace is a presentation layer only; it makes no security decisions.

* **Server is the authority.** Every action is authorized server-side (role, organization, no self-approval, subset-only grants). UI role gating
  (`overview.viewer.can_administer`) only hides controls; hidden endpoints still return 403.
* **No optimistic success.** Install, enable, update, rollback and uninstall report success only after the API returns 2xx, using the status the server returns.
* **Verification is displayed, never inferred.** The six-stage chain (archive safety, manifest validity, SHA-256 integrity, publisher/key trust, Ed25519 signature, revocation) is rendered exactly as reported; a failed stage leaves later stages "not evaluated". A package that fails any stage, is revoked, or is metadata-only is offered no install action.
* **Least privilege by default.** No permission or hostname is pre-selected when granting; `network:egress` requires an explicit hostname.
* **Secrets.** Secret configuration values are unsupported (refused by the server); the UI renders no input for them. Audit entries record configuration *keys*, not values. The UI renders no credentials or private keys because the API returns none.
* **Metadata-only entries** carry `executable: false` and `package_verified: false`, and the UI shows no install/enable control for them.
* **Dependencies:** the UI states that manifest dependencies are informational only and not enforced.
* **Tool-call approvals** are decided only by human administrators (server-enforced; agents refused); each approval is bound to plugin version, package hash, tool and input hash, single-use and expiring. The server does not prevent an administrator from approving their own tool call (install requests do forbid self-approval).
* Known gaps are listed in `STEP3_ACCEPTANCE_MATRIX.md` (no UI to execute plugin tools; non-secret configuration is visible to organization members).
