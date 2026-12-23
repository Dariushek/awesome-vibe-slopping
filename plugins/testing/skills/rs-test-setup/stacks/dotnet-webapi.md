# .NET web API recipe

Use the test framework the project has. For a new test project use TUnit.

When the project uses containers and `dotnet new list` shows the `RS web API tests` template, create the test project with it and skip to the first test: it brings the container setup and the fixture below. Delete its placeholder test with the first real one. Add the project with `dotnet sln add <project> --include-references false`.

The template needs a web API project to test. When the solution has none yet and `dotnet new list` shows the `RS web API` template, create it with that one, never with the stock `webapi`: it starts empty, with problem details and a health endpoint.

## Parts

| Part | Tool |
|------|------|
| App in-process | `WebApplicationFactory<Program>` from `Microsoft.AspNetCore.Mvc.Testing` |
| Database in a container | Testcontainers, such as `Testcontainers.PostgreSql` or `Testcontainers.MsSql`, with the engine's ADO.NET driver |
| In-memory provider | `Microsoft.EntityFrameworkCore.InMemory` |
| End-to-end | `Microsoft.Playwright` |

## Container, once per test run

```csharp
internal static class DatabaseSetup
{
    private static PostgreSqlContainer? container;
    private static string rootConnectionString = null!;

    [Before(Assembly)]
    public static async Task StartAsync()
    {
        container = new PostgreSqlBuilder(Image)
            .WithTmpfsMount("/var/lib/postgresql")
            .Build();

        await container.StartAsync();
        rootConnectionString = container.GetConnectionString();
    }

    [After(Assembly)]
    public static async Task StopAsync()
    {
        if (container is { })
        {
            await container.DisposeAsync();
        }
    }

    public static async Task<string> CreateDatabaseAsync()
    {
        var name = $"test_{Guid.NewGuid():N}";
        await using var connection = new NpgsqlConnection(rootConnectionString);
        await connection.OpenAsync();
        await using var command = new NpgsqlCommand($"CREATE DATABASE \"{name}\"", connection);
        await command.ExecuteNonQueryAsync();

        return new NpgsqlConnectionStringBuilder(rootConnectionString) { Database = name }.ConnectionString;
    }
}
```

- Pin the image tag. Mount the data directories of the engine on tmpfs.
- One container per run, one database per test.
- Create each test database over a connection, never through the shell of the container, so a container the tests did not start works the same.

## Long-lived container, optional

Offer it when starting the container takes more than a few seconds of every run. Two parts:

A script at the project root, `db-dev.sh`, with four commands:

| Command | Does |
|---------|------|
| `up` | Starts the container when it is not running. Removes a stopped one first and creates it again, never restarts it. |
| `down` | Removes the container. |
| `status` | Shows whether it runs and on which port. |
| `clean` | `down`, then `up`. The way to drop the test databases that pile up. |

- Same image tag and the same tmpfs mounts as the container the tests start.
- A container name unique to the project and a fixed host port that is no default of the engine, such as 15432 for PostgreSQL.
- A password that is used nowhere else. It is committed, so it protects nothing.
- An unknown command prints the usage and exits with 1.

A check in `StartAsync`, before the container starts:

```csharp
if (await IsReachableAsync(longLivedConnectionString))
{
    rootConnectionString = longLivedConnectionString;
    return;
}
```

- Try to open a connection with a timeout of one second. Any failure means not reachable.
- When reachable, start no container. Otherwise start one as above, which is what CI gets.
- Host, port and password in the setup match the script. Say so in a comment on both sides.
- The tests pass the same way with and without it. Nothing may require the script.

## Fixture, once per test

```csharp
internal abstract class ApiFixture : IAsyncDisposable
{
    private WebApplicationFactory<Program>? host;
    private WebApplicationFactory<Program>? factory;

    protected HttpClient Client { get; private set; } = null!;
    protected FakeMailSender Mail { get; } = new();

    [Before(Test)]
    public async Task SetUpAsync()
    {
        var connectionString = await DatabaseSetup.CreateDatabaseAsync();

        host = new WebApplicationFactory<Program>();
        factory = host.WithWebHostBuilder(builder =>
        {
            builder.UseSetting("ConnectionStrings:Default", connectionString);
            builder.ConfigureTestServices(ReplaceServices);
        });

        await PrepareDatabaseAsync(factory.Services);
        Client = factory.CreateClient();
    }

    public async ValueTask DisposeAsync()
    {
        // Set-up may have failed half way, so each part may be missing.
        Client?.Dispose();
        if (factory is { })
        {
            await factory.DisposeAsync();
        }

        if (host is { })
        {
            await host.DisposeAsync();
        }

        GC.SuppressFinalize(this);
    }

    protected virtual void ReplaceServices(IServiceCollection services)
    {
        services.RemoveAll<IMailSender>();
        services.AddSingleton<IMailSender>(Mail);
    }

    protected virtual async Task PrepareDatabaseAsync(IServiceProvider services)
    {
        await using var scope = services.CreateAsyncScope();
        await scope.ServiceProvider.GetRequiredService<AppDbContext>().Database.MigrateAsync();
    }

    protected async Task<Guid> GivenRegisteredBookAsync(RegisterBook command)
    {
        var response = await Client.PostAsJsonAsync("/books", command);
        var result = await response.Content.ReadFromJsonAsync<BookRegistration>();

        return result!.BookId;
    }
}
```

- Hand the database to the app as configuration, under the connection string name it reads. The app's own data registration stays under test, whatever the data access.
- Apply the migrations when the project has them, so the tests cover them. Otherwise `EnsureCreatedAsync`.
- Never drop the database after a test. The container goes away with the run; dropping is slow and flaky.
- When there is no web host, build the same fixture on a `ServiceCollection` with the module's registration and call its public API.

## Test

```csharp
internal class BookRentingTests : ApiFixture
{
    [Test]
    public async Task Book_out_of_copies_cannot_be_rented()
    {
        var bookId = await GivenRegisteredBookAsync(new RegisterBook("978-0-13-468599-1", "Clean Code", copies: 1));
        await GivenRentedBookAsync(bookId);

        var response = await Client.PostAsync($"/books/{bookId}/rent", null);

        await Assert.That(response.StatusCode).IsEqualTo(HttpStatusCode.Conflict);
    }
}
```

## Without containers

For a project that does not use containers. The fixture and the tests keep the shape above, only the database differs. There is no connection string to hand over, so `ReplaceServices` swaps the registration.

- EF Core: remove the app's `DbContextOptions<AppDbContext>` and register `UseInMemoryDatabase(name, root)`. Pass one shared `InMemoryDatabaseRoot` to every call, or scopes stop seeing each other's rows.
- Compute the database name in a variable before the options lambda. The lambda runs more than once, so an inline `Guid.NewGuid()` gives a different database each time.
- The in-memory provider checks no constraints and runs no real SQL. Unique indexes, transactions and raw SQL stay untested. Name them under `## Testing` in AGENTS.md.
- Plain SQL: a hand-written fake repository behind the repository interface, holding its rows in a dictionary. Register it as a singleton in place of the real one, so each test's app has its own store.
- The fake enforces the rules the database would, such as uniqueness, or the tests pass on behavior production rejects.

## End-to-end

- The suite starts the app on a real port with a fresh database and the same fakes. On .NET 10 or later use `UseKestrel` and `StartServer` on `WebApplicationFactory`; before that, start the app as a process and wait for its health endpoint.
- A separate frontend is built once per run and served by the app or started next to it.
- Mark the tests with a category, such as `[Category("E2E")]`, so the commit stage can leave them out and the push stage can select them.
- Select elements by role or label, never by CSS class.
