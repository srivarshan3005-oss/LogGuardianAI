# Security (Milestone 8)

## Authentication

JWT handling uses PyJWT with HS256 explicitly pinned, required `exp`, `iss`, `aud`, `sub`, `type`, and `role` claims, and configured issuer/audience. Refresh exchanges verify the account still exists and take the current role and organization from the database. Tokens issued before the issuer/audience claim change are intentionally rejected; users must sign in again after deployment.

Passwords must be at least 8 characters and contain lowercase, uppercase, and numeric characters. Production initial admin passwords must be bootstrapped explicitly with `ADMIN_BOOTSTRAP_PASSWORD`; the command requires 12+ characters and rejects common defaults.

## Secrets and providers

Gemini one-shot requests send credentials in `x-goog-api-key`, not URL query parameters. Do not enable HTTP wire/header logging in production unless authorization headers are redacted. Provider exceptions must not be serialized with request headers.

## Rate limiting and conversation locks

Authenticated limits key on verified JWT organization/user claims; unauthenticated requests use client IP. Production requires shared Redis for distributed rate-limit storage. Development without Redis falls back to per-process memory storage and is not globally enforced. Conversation generation uses PostgreSQL session advisory locks held for the generation lifetime; worker connection loss releases the lock. Non-PostgreSQL development uses a process-local guard only.

## Known boundaries

Refresh-token rotation is not backed by a persisted token-family/revocation table in this milestone. Password changes do not yet revoke all previously issued access tokens. These are known limitations, not claims of complete revocation support.

## Milestone 9 security notes

- Task list/detail/cancel APIs filter by authenticated user and organization server-side.
- Workflow definitions are validated server-side against the registered step-handler allow-list. Dependency references must resolve and form an acyclic graph. No arbitrary workflow code is evaluated.
- Agent plans are limited to registered specialists and six agents maximum. Async repository/infrastructure calls have a 120-second timeout. Agent failure details are not copied raw into user-visible task records.
- Production workflow queue claiming uses PostgreSQL row-level locking. Stale running tasks are marked failed rather than blindly replayed, avoiding duplicate external side effects.
- Existing tools registry indicates write/approval flow is not implemented; do not treat an agent response as authorization. Coding patch approval remains a separate, explicit user endpoint.
