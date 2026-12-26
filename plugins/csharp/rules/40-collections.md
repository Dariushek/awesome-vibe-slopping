## C# collections

- Parameters take the most general type the method needs: `IEnumerable<T>` when it enumerates once, `IReadOnlyCollection<T>` or `IReadOnlyList<T>` when it needs the count, the index or a second pass.
- Public methods return `IReadOnlyList<T>`, or `IReadOnlyCollection<T>`, `IReadOnlySet<T>` or `IReadOnlyDictionary<K,V>` when that is the shape. Never a mutable collection.
- Never return a mutable field as a read-only interface; the caller can cast it back. Return `AsReadOnly()` when callers may see later changes, a copy or an immutable collection when they must not.
- Return `IEnumerable<T>` or `IAsyncEnumerable<T>` only when the result is lazy on purpose, such as a stream too large to hold.
- `IQueryable<T>` and `Expression` never cross a repository's public API.
- A value object's collection is immutable, not only read-only: `ImmutableArray<T>` or a private copy.
- An entity keeps its child collection private and mutable, exposes it read-only and changes it only through its own methods.
- `ImmutableArray<T>` when updates are rare, `ImmutableList<T>` when they are frequent. Make several changes through `ToBuilder()` and one `ToImmutable()`.
- No immutable dictionary or set on a hot lookup path; lookups are several times slower than `Dictionary`.
- `FrozenDictionary` or `FrozenSet` for data built once and read many times, such as configuration or lookup tables. Never for data that changes, data read only a few times or keys from user input.
- Private and hot code keeps concrete types, such as `List<T>`, arrays and spans.
- Pick the collection by how it is read: `Dictionary` or `HashSet` for lookups by key, never a scan of a `List<T>`. `Queue<T>` for first-in first-out, never `Insert(0, ...)`.
- Set the capacity when the size is known or can be reasonably estimated.
- One lookup, not two: `TryGetValue` over `ContainsKey` followed by the indexer.
