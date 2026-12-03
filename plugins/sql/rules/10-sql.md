## SQL

### Connections

- Use the driver's connection pool. Open a connection late and return it early, one per operation.
- Never keep a connection in a long-lived object, never share one across threads or concurrent requests.
- Never disable pooling. An exhausted pool means a leaked connection: fix the leak, do not raise the pool size.
- One transaction per unit of work, kept short. Never hold one open across a remote call or user input.

### Queries

- Select only the columns needed. No `SELECT *` in application code.
- Filter, sort, aggregate and page in the database, never in memory after loading.
- No N+1 queries: never query inside a loop over results. Load related rows with a join or one query over all keys.
- Lazy loading stays off in any ORM. Load related data explicitly.
- Every query that returns a list is paged or limited. The server enforces a maximum page size.
- Keyset paging by default. Offset paging only when users jump to page numbers.
- Paging orders by a unique key, or ends the order with one, so pages never overlap or skip rows.
- Check existence with `EXISTS`, never by counting rows.
- Write set-based: one statement or batch for many rows, never one round trip per row.
- Values go in parameters. Never build SQL by concatenating them.
- Check the plan of new queries. Index what they filter, join and sort on.
- Endpoints never accept or return database rows or ORM entities. Map them to request and response types.
