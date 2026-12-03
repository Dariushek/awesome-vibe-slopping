## SQL operations and security

- Every query has a timeout. No unbounded statements.
- The application's database user gets only the permissions it needs. Migrations run as a separate user.
- Connection strings and passwords stay out of the repository.
- Reads from a replica can lag. Never read your own write from one.
