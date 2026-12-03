# Update and rollback guide
1. Review release notes, compatibility, migrations, and dependency changes.
2. Schedule downtime/maintenance window and notify users.
3. Back up PostgreSQL and uploads (see BACKUP_AND_RESTORE.md).
4. Keep the current release directory and configuration separately.
5. Pull/extract the new version into a new directory; do not overwrite `.env` or volumes.
6. Review environment changes and run `docker compose config`.
7. Apply migrations using the documented deployment process; then deploy and verify health, login, key features, and logs.
8. Roll back application files only if migration compatibility permits. Database rollback is not assumed safe; restore into a separate target first and plan recovery.
