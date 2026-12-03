## C# LINQ

- Enable the LINQ performance analyzers: CA1826, CA1827, CA1828, CA1829, CA1851 and CA1860.
- Never enumerate a deferred `IEnumerable<T>` twice. Materialize once with `ToList()` when a second pass is needed.
- Materialize only for a second pass or to end deferred execution, never by habit.
- `Length` or `Count` over `Count()` on collections. `Any()` over `Count() > 0` on sequences.
- `MinBy` and `MaxBy` over `OrderBy(...).First()`.
- `First` over `Single` unless the check for exactly one element is intended.
- No `ElementAt` or `Last` inside a loop over a lazy sequence.
- LINQ by default. A plain loop only in measured hot paths.
