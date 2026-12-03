## SQL migrations

- Every schema change is a migration in version control. Never change a schema by hand.
- Never edit a migration that has run anywhere. Add a new one.
- Changes ship without downtime, in steps across releases: add a column as nullable, backfill it, then add the constraint. Never rename or drop a column in the same release as the code that stops using it.
- Never lock a large table for long. Build indexes without blocking writes, such as `CREATE INDEX CONCURRENTLY`. Check whether a default or a type change rewrites the table on the engine in use.
- Data migrations are separate from schema migrations and run in batches.
- Review the SQL a migration tool generates before it runs.
