# Plugin Signing, Verification, Key Rotation and Revocation

> **Scope.** This document covers package *authenticity and integrity*. It does **not** make plugin
> execution safe or enabled. Execution is a separate, gated step (see PLUGIN_RUNTIME_ARCHITECTURE.md); in the metadata catalogue activation still fails
> closed (HTTP 409). A package that verifies successfully reports `execution_enabled: false`.

All tooling is free/open source: Python standard library + the `cryptography` package (Apache-2.0 / BSD).
No network access, paid service or hosted signing service is used. Run every command from the `backend`
directory (PowerShell and bash examples are both shown where they differ).

## 1. Package format (`.lgpkg`)

A deterministic ZIP:

| Entry | Purpose |
|---|---|
| `manifest.json` | Strict manifest, `"schema_version": 2` (see `PLUGIN_MANIFEST_SPEC.md`). |
| `files/**` | Payload. Never executed by the verifier. |
| `INTEGRITY.json` | SHA-256 and size of `manifest.json` and every `files/` entry, canonical JSON. |
| `SIGNATURE.json` | Ed25519 signature; binds publisher id, plugin id, version, `signed_at`, key id and the SHA-256 digest of `INTEGRITY.json`. |

Because the signature covers the integrity digest and the integrity file covers the manifest and every payload
file, changing any byte of authenticated content invalidates verification. ZIP container metadata that does not
affect content (timestamps, local-header redundancy) is *not* authenticated; the verifier returns only the
verified entry bytes, so such metadata can never alter what is installed.

Signatures are **domain separated** (`LogGuardianAI-plugin-package-v1` vs `LogGuardianAI-plugin-revocation-v1`)
so a package signature can never be replayed as a revocation signature or vice versa.

## 2. Key generation

Create one key pair per publisher, and a *separate* pair for the revocation authority.

```powershell
$env:LOGGUARDIAN_KEY_PASSPHRASE = "use-a-long-random-passphrase"   # >= 12 characters
python -m app.plugins.cli keygen --out-dir keys --name acme
python -m app.plugins.cli keygen --out-dir keys --name revocation-authority
```
```bash
export LOGGUARDIAN_KEY_PASSPHRASE='use-a-long-random-passphrase'
python -m app.plugins.cli keygen --out-dir keys --name acme
```

* Output: `keys/acme.private.pem` (PKCS#8, passphrase-encrypted, created with mode `0600`, never overwritten) and
  `keys/acme.public.json` (shareable).
* Passphrases come from `LOGGUARDIAN_KEY_PASSPHRASE` or `--passphrase-file`, never from a command-line argument.
  Creating an *unencrypted* key requires the explicit `--no-passphrase` flag.
* On Windows, POSIX file modes are not enforced; store private keys on an encrypted, access-restricted location.
* **Never** commit a private key, copy it into a plugin directory or place it in CI logs. `build` and `verify`
  both refuse any package that contains PEM private-key markers or key-like filenames (`*.pem`, `*.key`, `id_rsa`, ...).
* Back up private keys offline. Loss of a key means you must rotate (section 5).

## 3. Creating and signing a package

```bash
python -m app.plugins.cli init my-plugin --id my-plugin --publisher-id acme-corp --publisher-name "Acme Corp"
# edit my-plugin/manifest.json and add files under my-plugin/files/
python -m app.plugins.cli validate my-plugin
python -m app.plugins.cli build my-plugin -o my-plugin-0.1.0.lgpkg          # unsigned
python -m app.plugins.cli sign my-plugin-0.1.0.lgpkg --key keys/acme.private.pem -o my-plugin-0.1.0.signed.lgpkg
```

`build` validates the manifest, refuses symlinks / hidden files / oversize trees / key material, and produces
reproducible output. `sign` fully re-validates the package before signing. `inspect` gives an integrity-only view
and states explicitly that it did **not** check signature, trust or revocation.

## 4. Trust store and verification

The trust store is an administrator-controlled JSON file listing trusted publisher keys and revocation
authorities. It is intentionally not self-signed; protect it with file permissions.

```bash
python -m app.plugins.cli trust-add --trust trust.json --public-key keys/acme.public.json \
        --publisher-id acme-corp --publisher-name "Acme Corp"
python -m app.plugins.cli trust-add --trust trust.json --public-key keys/revocation-authority.public.json --revocation-authority
python -m app.plugins.cli revocation-create --key keys/revocation-authority.private.pem --sequence 1 -o revocations.json
python -m app.plugins.cli verify my-plugin-0.1.0.signed.lgpkg --trust trust.json \
        --revocations revocations.json --revocation-state revocation-state.json
```

Verification order (any failure rejects): archive safety, integrity, manifest v2, layout and secret scan,
signature document consistency (publisher/plugin/version/digest must match the manifest), publisher + key
trust (validity window), Ed25519 signature, revocation (key, publisher, package version, digest).

* An unsigned package, an unknown publisher, or a key not trusted *for that publisher* is rejected. A valid
  signature from an attacker's own key claiming a trusted publisher's id is rejected.
* A key may belong to only one principal; a publisher key cannot double as a revocation authority.
* The revocation list is **mandatory**. `--no-revocation-check` exists for offline development only; it prints a
  warning and the result reports `revocation_checked: false`.
* Exit codes: `0` verified, `1` rejected, `2` usage/I-O error. `--json` gives machine-readable output.

## 5. Key rotation

1. Generate a new key (section 2) and `trust-add` it for the **same** publisher id. Both keys now verify.
2. Sign new releases with the new key.
3. `trust-retire --trust trust.json --publisher-id acme-corp --key-id <old>`: packages signed by the old key still
   verify but carry the warning *"signed with a retired key"*.
4. When all supported releases have been re-signed, remove the old key (`TrustStore.remove_key`) or let its
   `not_after` window lapse. Packages signed only by the removed key are then rejected.
5. If the old key was **compromised**, do not wait: revoke it (section 6). Revocation overrides the trust store.

## 6. Revocation

A revocation list is a JSON envelope signed by a trusted revocation authority. It can revoke:
a **signing key** (`--revoke-key`), a whole **publisher** (`--revoke-publisher`), a **package version**
(`--revoke-package plugin-id@1.2.3`), or an exact package **digest** (`--revoke-digest`).

```bash
python -m app.plugins.cli revocation-create --key keys/revocation-authority.private.pem --sequence 2 \
        --revoke-key <key_id> --reason "key compromised" -o revocations.json
python -m app.plugins.cli revocation-verify revocations.json --trust trust.json
```

Enforced properties:

* signed by a currently valid authority key present in the local trust store (fail closed otherwise);
* **monotonic `sequence`** with a persisted high-water mark (`--revocation-state`): an older list is rejected
  as a rollback, a corrupt state file fails closed, and the mark advances only after a successful verification;
* maximum validity of **90 days**; expired or future-dated lists are rejected, so a stale list cannot be replayed
  forever. Issue a fresh list (higher sequence) before the old one expires;
* strict schema, 1 MiB size cap, 10,000 entries per category, no duplicate JSON keys.

Revocation is effective **regardless of signing time** (conservative): a revoked key invalidates every package it signed.

## 7. Archive and manifest hardening (summary)

Rejected: `..`/absolute/backslash/drive/control-character/non-ASCII paths, hidden files, Windows device names,
paths outside `manifest.json` and `files/`, symlinks and special files, directory entries, encrypted entries,
non-STORED/DEFLATED compression, archive comments, duplicate and case/Unicode-colliding names, more than 256 entries,
files over 5 MiB, more than 20 MiB expanded, packages over 10 MiB, compression ratios over 100:1, size headers that
lie about content, overlapping entries, corrupt streams. Manifests: 64 KiB cap, UTF-8 only, no BOM, no duplicate keys,
no NaN/Infinity, bounded nesting, unknown fields rejected.

## 8. Known limitations (honest status)

* Verification does not execute anything and does not make plugin code safe; isolation is provided by the separate
  runtime (PLUGIN_RUNTIME_ARCHITECTURE.md), which re-runs this verification before every execution.
* The trust store and revocation high-water mark are plain files: an attacker with write access to the host can alter
  them. Protect them with OS permissions; they are not a defence against a compromised host.
* There is no online revocation distribution, transparency log, or timestamping authority. `signed_at` is
  publisher-asserted and is only sanity-checked against clock skew (5 minutes).
* Key custody (HSMs, hardware tokens) is out of scope; keys are files.
* The modules are wired into `/api/v1/plugin-runtime/*` (off by default); HTTP-level tests of those routes are BLOCKED in the
  development environment (FastAPI not installed) - see PLUGIN_RUNTIME_TEST_REPORT.md.
* Dependency vulnerability scanning (`pip-audit`) of `cryptography==50.0.2` was BLOCKED (no network).
