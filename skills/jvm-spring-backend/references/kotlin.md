# Kotlin Rules

Loaded when `.kt` or `.kts` files are present or changed. Target the repo's pinned `KOTLIN_VERSION`.

- `val` and read-only `List`/`Set`/`Map` in signatures (Kotlin coding conventions); `var` only for state that must mutate.
- Prefer immutable `data class` / `sealed interface` / `value class` and functional collection ops (`map`, `filter`, `fold`, `associate`, `groupBy`, `flatMap`) over mutable accumulators and `for`/`while` loops.
- `!!` only where non-null is proven at that line.
- Constructor dependencies are `private val` in the primary constructor; never `@Autowired lateinit var` (**BLOCKER**).
- `@Entity` is a regular class, never a `data class` (**BLOCKER**).
- In `suspend` code, `runCatching` or `catch (e: Exception)` swallows `CancellationException`: rethrow it. Never call `runBlocking` inside `suspend` code.
- **Docs:** For Kotlin stdlib, coroutines, or version-specific syntax, query Context7 (`/jetbrains/kotlin`) when available, otherwise `https://kotlinlang.org/docs/`.
