## C# strings

- Interpolation or `+` for a fixed number of parts. They compile to a single allocation.
- `StringBuilder` only in loops or when the number of appends is unknown. Never `+=` in a loop. Set its capacity when the length can be estimated.
- `string.Join` or `string.Concat` to join a collection.
- `string.Create` or `TryFormat` into a span for measured hot paths.
- Compare with an explicit `StringComparison`, `Ordinal` or `OrdinalIgnoreCase` unless the text is shown to users. Never `ToLower()` or `ToUpper()` to compare.
- Log with message templates or `[LoggerMessage]`, never interpolated strings.
- Keys and identifiers in hot paths are never strings built per call. Use a `record struct`, a tuple or an enum.
- Output goes straight to the `Stream`, `TextWriter` or `IBufferWriter<char>`. Never build a string only to write it.
- Parse with spans: `AsSpan()`, `MemoryExtensions.Split`, `EnumerateLines`, and `Parse` overloads that take a span, over `Split` and `Substring`.
