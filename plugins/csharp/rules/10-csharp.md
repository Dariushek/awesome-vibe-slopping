## C#

- Follow the project's .editorconfig and analyzers.
- Never suppress an analyzer warning without a justification comment.
- Nullable reference types stay enabled. Use `!` only when non-null is proven, never to silence a warning.
- Async all the way. No `.Result` or `.Wait()`. Pass `CancellationToken` through.
- Prefer records for immutable data and DTOs.
- Endpoints never accept or return entities. Request and response DTOs per use case.
- No interface for a single implementation, unless it crosses a module or layer boundary.
- Read the rs-csharp-performance skill before writing or reviewing a hot path, code that reads or returns data of unbounded size, a buffer, a pool, a cache or an app published with AOT.
- When adding or removing an endpoint, update the project's `.http` file, if it has one.
