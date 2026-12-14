# Production recovery — Lab 6 Delivery

## Incident — 12.12.2026

Production became unavailable after the original
PostgreSQL host stopped resolving.

Render logs:
psycopg.OperationalError: failed to resolve host
[Errno -2] Name or service not known

The likely cause was expiration of the free PostgreSQL
instance.

## Database recovery

- New database: uborochka-db-v2.
- PostgreSQL version: 18.
- Region: Oregon.
- Backup created: 2026-12-10 17:28:47 UTC.
- Backup format: PostgreSQL CUSTOM.
- Backup size: 12 KB.
- Restore completed without reported errors.
- Restored users: 1.
- Restored assessments: 5.
- Restored recommendations: 5.
- Total restored records: 11.

DATABASE_URL was updated to use the new database.
Records created after the backup are not included.

## Production recovery

During recovery, documentation commit 7f34ffb
was deployed twice.

The original release commit was subsequently
deployed explicitly.

- Final deploy: 2026-12-12 19:09:57 UTC.
- Deploy duration: 24.3 seconds.
- Render status: Deploy succeeded / Live.
- Production URL: https://uborochka-xd8j.onrender.com
- Release tag: lab6-delivery-release.
- Production SHA: 9a18d638749d7bcd7a621bdf20ab373fa677738b.

## External verification

Verified from GitHub Codespaces:
2026-12-12 19:11:38 UTC.

- GET /health: HTTP 200.
- Response: healthy.
- Commit: 9a18d638749d7bcd7a621bdf20ab373fa677738b.
- GET /live: HTTP 200.
- Response: alive.
- GET /: HTTP 200.
- Total response time: 0.272482 seconds.

The production SHA matches the release tag.

## Freeze impact

The original freeze was announced on 10.12.2026
at 18:36:56 UTC.

A previous verification confirmed 47.4 elapsed hours.

The freeze was subsequently interrupted by emergency
infrastructure recovery on 12.12.2026.

The original release tag was not modified.
A new freeze is required after recovery.
