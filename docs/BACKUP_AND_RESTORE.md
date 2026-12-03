# Backup and restore

Back up PostgreSQL with `pg_dump -Fc` and restore into a disposable database first with `pg_restore --clean --if-exists` only against that disposable target. Back up the upload volume separately; uploaded files and database metadata must be restored as a coordinated set. Redis is used for transient rate-limit state and does not replace database backups.

Example backup: `pg_dump -Fc "$DATABASE_URL" -f logguardian.dump`. Example restore to a disposable target: `createdb logguardian_restore_test` then `pg_restore -d logguardian_restore_test logguardian.dump`. Validate application startup, row counts, and file references before any production cutover. Never test restore commands against the live database. Encrypt backups at rest and restrict access.

## Milestone 9 queue records

`workflow_runs` and `workflow_step_runs` are durable execution records and are part of the PostgreSQL backup. Back up PostgreSQL and the shared upload volume together according to your recovery-point objectives. After restoring, start the API and worker only after migrations and database integrity checks complete. Running tasks older than six hours are marked failed by the worker rather than replayed automatically; inspect them and explicitly start a new run where safe. No live restore was performed for this release because PostgreSQL was unavailable in the implementation environment.
