## C# memory and pooling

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
