## C# AOT and trimming

- Write AOT-friendly code by default. Publish with AOT only when startup time or memory matters and the frameworks used support it.
- Libraries set `<IsAotCompatible>true</IsAotCompatible>`. Apps enable the trim and AOT analyzers. Trim and AOT warnings are errors.
- Source generators over runtime reflection: `JsonSerializerContext`, `[GeneratedRegex]`, `[LoggerMessage]`, the configuration binding generator, `[OptionsValidator]`.
- No `Activator.CreateInstance`, `Type.GetType` by name, `Reflection.Emit`, `dynamic` or `Expression.Compile` at runtime.
- Register services explicitly. No assembly scanning.
- Map types by hand or with a source-generated mapper. No reflection-based mappers.
- When reflection cannot be avoided, annotate it with `[DynamicallyAccessedMembers]`. Never suppress the warning.
