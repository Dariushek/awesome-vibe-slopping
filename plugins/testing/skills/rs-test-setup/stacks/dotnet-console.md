# .NET console app recipe

Use the test framework the project has. For a new test project use TUnit.

When `dotnet new list` shows the `RS console app tests` template, create the test project with it and skip to the first test: it brings the fixture below. Delete its placeholder test with the first real one. Add the project with `dotnet sln add <project> --include-references false`.

The template needs a console app to test. When the solution has none yet and `dotnet new list` shows the `RS console app` template, create it with that one, never with the stock `console`: it starts on the generic host, with logs on stderr, Ctrl+C handling and exit codes. Pass `--cli` to parse arguments with System.CommandLine.

## Conventions the tests rely on

The template's app follows them. Bring an app made another way to the same shape before the first test, with the user's OK.

- `Program.CreateBuilder` builds the host and `Program.RunAsync(host, args)` runs it and returns the exit code. `Main` only calls the two.
- The app writes through `ConsoleOutput`, never `Console`, so tests can capture what it writes. Standard output is for results, logs go to standard error.
- Arguments go to the app, never to configuration.
- Exit codes: `0` success, `1` unhandled exception, `130` cancelled.
- The test project is named `<App>.Tests`. The app grants internals access to that name only.

Record these under `## Testing` in AGENTS.md, so code written later keeps them.

## Parts

| Part | Tool |
|------|------|
| App in-process | `Program.CreateBuilder` and `Program.RunAsync` |
| Output | `StringWriter` in a `ConsoleOutput` registered over the real one |
| Database | As in `dotnet-webapi.md`: container, long-lived container, without containers |
| End-to-end | The built app started as a process |

## Fixture, once per run of the app

```csharp
internal abstract class ConsoleFixture
{
    protected FakeMailSender Mail { get; } = new();

    protected async Task<RunResult> RunAsync(params string[] args)
    {
        using var output = new StringWriter();
        using var error = new StringWriter();

        var builder = Program.CreateBuilder();
        builder.Services.AddSingleton(new ConsoleOutput(output, error));
        ReplaceServices(builder.Services);

        using var host = builder.Build();
        var exitCode = await Program.RunAsync(host, args);

        return new RunResult(exitCode, output.ToString(), error.ToString());
    }

    protected virtual void ReplaceServices(IServiceCollection services)
    {
        services.RemoveAll<IMailSender>();
        services.AddSingleton<IMailSender>(Mail);
    }

    protected async Task GivenImportedOrdersAsync(params Order[] orders)
    {
        var file = await GivenFileAsync("orders.csv", OrdersCsv.Write(orders));
        var result = await RunAsync("import", file);

        await Assert.That(result.ExitCode).IsEqualTo(0);
    }
}
```

- A fresh host per run. A test may run the app several times; state carries over only through what the app stores.
- `Given` helpers run the app's own commands, never write its store directly.
- Files the app reads or writes go to a directory of the test, such as `Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString("N"))`, passed as an argument. Never the working directory.
- When the app reads standard input, add a `TextReader` next to the writers in `ConsoleOutput` and never read `Console.In`.

## With a database

The fixture creates one database per test, as `dotnet-webapi.md` describes, and hands it to the app as configuration. Services read configuration while the host is built, so it must be in place before `CreateBuilder` registers them. Give `CreateBuilder` an optional settings parameter:

```csharp
public static HostApplicationBuilder CreateBuilder(IReadOnlyDictionary<string, string?>? settings = null)
{
    var builder = Host.CreateApplicationBuilder(new HostApplicationBuilderSettings { ContentRootPath = AppContext.BaseDirectory });
    builder.Configuration.AddInMemoryCollection(settings ?? new Dictionary<string, string?>());
    // registrations follow
}
```

The fixture creates the database once per test in a `[Before(Test)]` method, passes `["ConnectionStrings:Default"] = connectionString` on every run and applies the migrations before the first one.

## Test

```csharp
internal class OrderImportTests : ConsoleFixture
{
    [Test]
    public async Task Order_without_customer_is_rejected()
    {
        var file = await GivenFileAsync("orders.csv", "id,customer\n42,\n");

        var result = await RunAsync("import", file);

        await Assert.That(result.ExitCode).IsEqualTo(ExitCodes.InvalidInput);
        await Assert.That(result.Error).Contains("Order 42 has no customer");
    }
}
```

- Assert on the exit code and on what the app wrote, never on log lines. Logs are no contract.
- Expected failures get their own exit codes, next to the template's. `1` stays for crashes.

## End-to-end

- Start the built app as a process: `dotnet <App>.dll` from the test output folder, where the project reference puts it with its `appsettings.json`. No publish step.
- Pass configuration through environment variables, such as `ConnectionStrings__Default`, and a fresh database as above.
- Fakes in the test process cannot reach the app's process. Point the app at fakes served over HTTP through configuration, or leave that call out of the end-to-end test and name it under `## Testing` in AGENTS.md.
- Redirect standard output and error, wait for the exit with a timeout and assert on the exit code and the output.
- Mark the tests with a category, such as `[Category("E2E")]`, so the commit stage can leave them out and the push stage can select them.
