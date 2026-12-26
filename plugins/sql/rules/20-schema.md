## SQL schema

- The database enforces invariants too: `NOT NULL`, foreign keys, unique and check constraints. Never rely on application code alone.
- Index every foreign key. PostgreSQL does not create them.
- Money as `decimal` or `numeric`, never a floating point type.
- Timestamps in UTC, in a type with a time zone, such as `timestamptz`.
- Primary keys are sequential: an identity column or UUIDv7. Never random UUIDs as clustered keys, they fragment the index. SQL Server does not sort UUIDv7 by time: use `NEWSEQUENTIALID()` or the ORM's sequential generator there.
- Names follow one convention across the schema.
