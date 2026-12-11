## Union types

- Return a union for an expected failure instead of `bool` with `out`, `null` or an exception, such as `ParseResult<T>(T, ParseError)` or `GetUserResult(User, UserNotFound, AccessDenied)`.
- Accept a union instead of `object` for a fixed set of types you don't own, such as `ExternalId(int, string, Guid)`.
- Match a union with a `switch` expression. Only it is checked for missing cases; a `switch` statement or an `if` chain is not.
- A missing case, CS8509, is only a warning. Make it an error with `<WarningsAsErrors>CS8509</WarningsAsErrors>` or `TreatWarningsAsErrors`.
- A union is a struct, so `default` holds no case and `Value` is null. Add a `null =>` arm wherever a default value can reach the switch.
- No union for bugs or broken invariants; throw. No union for cases without data; use an enum. No union for cases that share behavior; use a class hierarchy.
- No union in a public library API that will grow. A new case breaks every consumer's exhaustive switch.
- A value-type case is boxed. On a hot path measure, or write a custom struct marked `[Union]` with `HasValue` and `TryGetValue`.
