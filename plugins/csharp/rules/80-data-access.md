## C# data access

The .NET side of the SQL rules.

### Connections

- Get connections with `await using`, one per operation.
- One connection string per database, built once. ADO.NET keeps a pool per distinct string.
- Npgsql: register one `NpgsqlDataSource` as a singleton and get connections from it.

### DbContext

- A `DbContext` is one unit of work. Never a singleton, never shared across threads, never two queries on it at once.
- `AddDbContextPool` by default. A pooled context takes only options in its constructor, has no scoped services, no `OnConfiguring` and no mutable fields.
- Per-request state, such as a tenant ID, with pooling: `AddPooledDbContextFactory` and a scoped factory that sets it on each context.
- `IDbContextFactory<T>` in singletons, background services and Blazor Server. Dispose each context it creates.

### Queries

- Project to the DTO with `Select` inside the query. Never map after `ToList()`: the whole entity is already loaded.
- Read-only entity queries use `AsNoTracking()`, or `AsNoTrackingWithIdentityResolution()` when includes repeat entities. Read-only contexts set `QueryTrackingBehavior.NoTracking` as default. Never for entities that will be updated.
- Never `ToList()`, `AsEnumerable()` or client evaluation before `Where`, `OrderBy`, `Skip` or `Take`.
- Load related data with `Include` or a projection. Never `UseLazyLoadingProxies`. `AsSplitQuery()` when several collection `Include`s multiply rows.
- `Any()` over `Count() > 0`. `FirstOrDefault` or `SingleOrDefault` over fetching a list.
- Bulk changes with `ExecuteUpdate` and `ExecuteDelete`, never load, change and save row by row.
- One `SaveChanges` per unit of work, never one per entity in a loop.
- Compiled queries with `EF.CompileAsyncQuery` only for measured hot paths.
- Raw SQL through `FromSql` or parameters. Never `FromSqlRaw` or `ExecuteSqlRaw` with concatenated values.
- Check the generated SQL of new queries with `ToQueryString()` or logging.
