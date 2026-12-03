## C# data access

### Connections

- ADO.NET providers pool connections. Open late, close early: one connection per operation, with `await using`.
- Never keep a connection in a field or a singleton, never share one across threads.
- One connection string per database, built once. Each distinct string gets its own pool.
- Never disable pooling. "Max pool size reached" means a leaked connection: fix the leak, do not raise `Max Pool Size`.
- Npgsql: register one `NpgsqlDataSource` as a singleton and get connections from it.

### DbContext

- A `DbContext` is one unit of work. Never a singleton, never shared across threads, never two queries on it at once.
- `AddDbContextPool` by default. A pooled context takes only options in its constructor, has no scoped services, no `OnConfiguring` and no mutable fields.
- Per-request state, such as a tenant ID, with pooling: `AddPooledDbContextFactory` and a scoped factory that sets it on each context.
- `IDbContextFactory<T>` in singletons, background services and Blazor Server. Dispose each context it creates.

### Queries

- Project with `Select` to the shape you need. Never load entities to read a few columns.
- Project to the DTO inside the query. Never map after `ToList()`: the whole entity is already loaded.
- Lazy loading stays off. Load related data explicitly.
- Read-only entity queries use `AsNoTracking()`, or `AsNoTrackingWithIdentityResolution()` when includes repeat entities. Read-only contexts set `QueryTrackingBehavior.NoTracking` as default. Never for entities that will be updated.
- Filter, sort and page in the database. Never `ToList()`, `AsEnumerable()` or client evaluation before `Where`, `OrderBy`, `Skip` or `Take`.
- No N+1 queries: never query inside a loop over results. Load related data with `Include` or a projection.
- `AsSplitQuery()` when several collection `Include`s multiply rows.
- Every query that returns a list is paged or limited. The server enforces a maximum page size.
- Keyset paging by default. Offset paging with `Skip` only when users jump to page numbers.
- Paging uses a stable `OrderBy`.
- `Any()` over `Count() > 0`. `FirstOrDefault` or `SingleOrDefault` over fetching a list.
- Bulk changes with `ExecuteUpdate` and `ExecuteDelete`, never load, change and save row by row.
- One `SaveChanges` per unit of work, never one per entity in a loop.
- Compiled queries with `EF.CompileAsyncQuery` only for measured hot paths.
- Raw SQL only through `FromSql` or parameters, never string concatenation.
- Check the generated SQL of new queries: `ToQueryString()` or logging. Index what they filter and sort on.
