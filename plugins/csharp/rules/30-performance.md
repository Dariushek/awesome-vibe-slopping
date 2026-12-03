## C# performance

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
