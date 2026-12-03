# Project import, checks and repair API

Upload a ZIP through `POST /api/coding/projects/import`. Archive entries are checked for absolute paths, parent traversal, symlinks, excessive file count, per-file size, total expanded size and suspicious compression ratios. The original archive is retained separately. Workspaces use random server-generated names.

Static analysis records file hashes, detected language extensions, manifests, test-path heuristics, basic import references and Python AST symbols. A Python syntax finding carries the parser's exact line number. Other language support in this build is detection-only unless a fixed check is shown in the project check catalog.

Only allowlisted command IDs are accepted. Execution is Docker-only and network-disabled. A patch proposal is a unified diff submitted to the patch API; the backend validates paths and limits, checks it against a separate copy, then requires an explicit one-time decision. Applied patches are marked `applied_unverified`. Create a checkpoint before risky work. Rollback creates a new version from the retained checkpoint snapshot.
