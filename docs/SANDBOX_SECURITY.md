# Coding sandbox security notes

- No uploaded code is run on the application host.
- The API accepts fixed command identifiers, not shell strings.
- Docker CLI and daemon are checked before each run. Missing Docker means `NOT AVAILABLE`.
- Every run receives a fresh disposable copy of the project workspace, not the source workspace.
- Containers use `--network=none`, `--read-only`, `--cap-drop=ALL`, `no-new-privileges`, UID/GID 65534, `--pids-limit=128`, `--memory=768m`, `--cpus=1.0`, and a 64 MiB noexec/nosuid tmpfs.
- The only host bind mount is the copied project workspace. Common secret-bearing files (`.env*`, private-key/certificate files, `credentials.json`, `secrets.*`, and Terraform state files) are excluded from that disposable execution copy.
- Application environment variables, database credentials, Docker socket and secrets are not passed to the container.
- The runner has a 120-second default wall-clock timeout.

**Known gaps:** Docker storage disk quotas and a custom seccomp profile are not configured; output capture is not yet robustly streaming-bounded; timeout descendant cleanup has not been validated against a live daemon; dependency-install mode with destination allowlisting is not implemented. The sandbox must not be described as fully hardened until these controls and the full adversarial suite pass against real Docker.
