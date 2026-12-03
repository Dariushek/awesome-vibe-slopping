## C# caching

- Cache only after a measurement, for data read often, changed rarely and allowed to be stale for a known time. Fix a slow query before caching it.
- `HybridCache` by default. `IMemoryCache` only for single-instance apps or data local to each node.
- Every entry has an expiration. A memory cache sets `SizeLimit`.
- Keys contain every input that changes the result, such as tenant, user, culture and permissions.
- Decide invalidation when adding the entry: remove by key or tag on write, or a short expiration that matches the staleness allowed.
- Cache immutable DTOs. Never tracked entities, a `DbContext` or objects callers can change.
- Output caching for public `GET` responses. A response that depends on the user is never cached without the user in the key.
