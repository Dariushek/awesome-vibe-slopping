---
name: rs-csharp-performance
description: Rules for C# code where speed or memory matters, covering allocations, generics, pooling, streaming, AOT and caching. Use before writing or reviewing C# on a hot path, code that reads or returns data of unbounded size, a buffer, pool or cache, or an app published with AOT.
---

# C# performance

If the project has `.agents/overrides/rs-csharp-performance.md`, read it first. Where it conflicts with this skill, it wins.

Apply the sections the code touches.

## Allocations and generics

- Readability first. Take the cheaper construct when it costs no readability. Never restructure code for speed without a measurement.
- `Span<T>` and `ReadOnlySpan<T>` over substrings and array copies for slicing and parsing.
- `readonly struct` or `ref struct` for small, short-lived values that would otherwise allocate.
- `ValueTask` when a method usually completes synchronously, `Task` otherwise. Never await a `ValueTask` twice or store it.
- No `async` state machine for a method that only returns another task, unless it has a `using` or `try` around the call.
- Keep the runtime's GC defaults. Change GC settings only after a measurement, in the csproj or runtimeconfig, never in app.config.
- Structs implement `IEquatable<T>` and override `GetHashCode`, or are a `record struct`. Never a struct without them as a dictionary or set key.
- Generic parameters with constraints, such as `where T : IEquatable<T>`, over interface or `object` parameters for value types.
- No non-generic collections from `System.Collections`.
- Structs that are sorted or used as keys in sorted collections implement `IComparable<T>`.
- Generic code compares with `EqualityComparer<T>.Default.Equals(a, b)`, never `a.Equals(b)`.
- Initialize a generic struct with `default`, not `new T()`, unless its constructor must run. `new T()` compiles to `Activator.CreateInstance<T>()`.
- Generic code that creates instances takes a factory or a `static abstract` interface member, not a `new()` constraint.
- Hot paths return a collection or a struct enumerator, not an iterator block. Each `yield` method call allocates.
- New APIs take `params ReadOnlySpan<T>`, not `params T[]`, when the project's language version allows it.
- Hot paths avoid `params object[]` APIs. They allocate an array and box value types.
- Hot paths use `static` lambdas and pass state through overloads that take a state argument, such as `GetOrAdd(key, factory, arg)`. A capturing lambda allocates a closure and a delegate per call.
- Captured variables live in the narrowest scope. The closure is allocated when that scope starts, even if the lambda never runs.
- Hot paths cache delegates to instance methods in a field. Each conversion of an instance method group allocates.
- Local functions that are only called directly, never converted to a delegate, do not allocate for their captures.

## Memory and pooling

- Pool only what is expensive to create or holds a resource. Gen0 collections are cheap; never pool plain objects without a measurement.
- `ArrayPool<T>.Shared` for temporary buffers of about 1 KB and up in hot paths. Rent and return in `try`/`finally`.
- A rented array can be longer than requested: slice it to the length you asked for. Never use it after returning it, never return it twice. Pass `clearArray: true` when it held secrets.
- `stackalloc` for small buffers under a fixed limit, such as 256 bytes, with `ArrayPool<T>` above it. Never `stackalloc` a size that comes from input without that limit.
- `MemoryPool<T>` and `IMemoryOwner<T>` when buffer ownership crosses an `await` or a method boundary. The owner disposes it.
- `RecyclableMemoryStream` from `Microsoft.IO.RecyclableMemoryStream` over `new MemoryStream()` for large or frequent streams.
- `System.IO.Pipelines` for parsing streams, not hand-managed buffers.
- `ObjectPool<T>` from `Microsoft.Extensions.ObjectPool` only for expensive, stateful objects, such as `StringBuilder` in a hot path. Reset the state on return.
- Create expensive immutable objects once and reuse them: one `JsonSerializerOptions` instance, never one per call. Source-generated `JsonSerializerContext` in hot paths.
- `[GeneratedRegex]` over `new Regex(...)`. Never build a regex per call.

## Streaming

- Stream data whose size depends on input or grows over time. Never load it whole into memory or call `ToList()` on it.
- Database reads: `AsAsyncEnumerable()` with `AsNoTracking()` in EF Core, `QueryUnbufferedAsync` in Dapper, `CommandBehavior.SequentialAccess` for large columns.
- A streaming read holds its connection. For slow work per row, read in batches with keyset paging instead.
- Large writes in batches: `SaveChanges` and `ChangeTracker.Clear()` per batch, or bulk copy, such as `SqlBulkCopy` or Npgsql `COPY`.
- Files: `File.ReadLines` or a `StreamReader`, never `ReadAllText` or `ReadAllLines` on files that can be large.
- JSON: `DeserializeAsyncEnumerable` for large arrays, `SerializeAsync` straight to the stream, never to a string first.
- HTTP responses: `HttpCompletionOption.ResponseHeadersRead` and read the body as a stream.
- Endpoints return `IAsyncEnumerable<T>` for large results. Large uploads use `MultipartReader` with a request size limit, never a buffered `IFormFile`.
- Pass `CancellationToken` to every streaming call.

## AOT and trimming

- Write AOT-friendly code by default. Publish with AOT only when startup time or memory matters and the frameworks used support it.
- Libraries set `<IsAotCompatible>true</IsAotCompatible>`. Apps enable the trim and AOT analyzers. Trim and AOT warnings are errors.
- Source generators over runtime reflection: `JsonSerializerContext`, `[GeneratedRegex]`, `[LoggerMessage]`, the configuration binding generator, `[OptionsValidator]`.
- No `Activator.CreateInstance`, `Type.GetType` by name, `Reflection.Emit`, `dynamic` or `Expression.Compile` at runtime.
- Register services explicitly. No assembly scanning.
- Map types by hand or with a source-generated mapper. No reflection-based mappers.
- When reflection cannot be avoided, annotate it with `[DynamicallyAccessedMembers]`. Never suppress the warning.

## Caching

- Cache only after a measurement, for data read often, changed rarely and allowed to be stale for a known time. Fix a slow query before caching it.
- `HybridCache` by default. `IMemoryCache` only for single-instance apps or data local to each node.
- Every entry has an expiration. A memory cache of your own is a singleton with a `SizeLimit`. Never set one on the shared `IMemoryCache`: every entry then needs a size, and libraries that give none fail.
- Keys contain every input that changes the result, such as tenant, user, culture and permissions.
- Decide invalidation when adding the entry: remove by key or tag on write, or a short expiration that matches the staleness allowed.
- Cache immutable DTOs. Never tracked entities, a `DbContext` or objects callers can change.
- Output caching for public `GET` responses. A response that depends on the user is never cached without the user in the key.
