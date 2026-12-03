## C# concurrency

- The thread pool is the pool. Never `new Thread` for work, never write a thread pool.
- Never block a pool thread on async work: no `.Result`, `.Wait()` or `GetAwaiter().GetResult()`.
- No `Task.Run` in request code. It only moves the work to another pool thread. Use it for CPU-bound work off a UI thread.
- Long blocking loops run in a `BackgroundService` or a task with `TaskCreationOptions.LongRunning`.
- Bound concurrency: `Parallel.ForEachAsync` with `MaxDegreeOfParallelism`, or `SemaphoreSlim`. Never `Task.WhenAll` over an unbounded input.
- `Channel<T>`, bounded by default, for producer and consumer queues. Never `BlockingCollection<T>` in async code.
- Never `lock` around an `await`. Use `SemaphoreSlim` for async mutual exclusion.
- Shared state: immutable data or `Concurrent*` collections first, `Interlocked` for counters, `lock` last.
- Change `ThreadPool.SetMinThreads` only after measuring starvation.
- Libraries use `ConfigureAwait(false)` on every await, `await using` and `await foreach` included, enforced with CA2007. App code does not.
- UI code never uses `ConfigureAwait(false)` before touching the UI.
