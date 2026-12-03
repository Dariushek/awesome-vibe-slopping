## C# streaming

- Stream data whose size depends on input or grows over time. Never load it whole into memory or call `ToList()` on it.
- Database reads: `AsAsyncEnumerable()` with `AsNoTracking()` in EF Core, `QueryUnbufferedAsync` in Dapper, `CommandBehavior.SequentialAccess` for large columns.
- A streaming read holds its connection. For slow work per row, read in batches with keyset paging instead.
- Large writes in batches: `SaveChanges` and `ChangeTracker.Clear()` per batch, or bulk copy, such as `SqlBulkCopy` or Npgsql `COPY`.
- Files: `File.ReadLines` or a `StreamReader`, never `ReadAllText` or `ReadAllLines` on files that can be large.
- JSON: `DeserializeAsyncEnumerable` for large arrays, `SerializeAsync` straight to the stream, never to a string first.
- HTTP responses: `HttpCompletionOption.ResponseHeadersRead` and read the body as a stream.
- Endpoints return `IAsyncEnumerable<T>` for large results. Large uploads use `MultipartReader` with a request size limit, never a buffered `IFormFile`.
- Pass `CancellationToken` to every streaming call.
