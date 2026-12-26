## SQL transactions and concurrency

- Records users edit carry a version column for optimistic concurrency. A conflict is reported, never overwritten.
- Never check, then insert: it races, and so does a plain `MERGE`. Use a unique constraint, `INSERT ... ON CONFLICT` or, on SQL Server, `MERGE` with `HOLDLOCK`.
- A queue in a table takes work with `FOR UPDATE SKIP LOCKED`.
- Retry deadlocks and serialization failures, and only those. Retry the whole transaction, never one statement.
- Take locks in a consistent order across code paths.
- Know what the isolation level allows. Read committed, the usual default, permits non-repeatable reads. Raise it only for the transactions that need it.
