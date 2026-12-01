# Java Rules

Loaded when `.java` files are present or changed. Target the repo's pinned `JAVA_VERSION` idioms (e.g. Java 17/21 `record`, `sealed interface`, pattern matching `switch`, virtual threads).

- Prefer immutable types (`record`, `final` fields, `List.copyOf`/`Set.copyOf`/`Map.copyOf`, unmodifiable collections) over mutable DTOs and setter-heavy beans.
- Prefer functional Stream pipelines (`map`, `filter`, `flatMap`, `groupingBy`, `toList()`) over mutable accumulator loops unless early exit, checked exceptions, or measured hot-path perf makes a loop clearer.
- Constructor injection with `private final` fields (no `@Autowired` / `@Inject` on fields — **BLOCKER**).
- Never return `null` for collections (return empty collections); use `Optional` for absent return values, never for fields or method parameters.
- On virtual threads, avoid `synchronized` blocks around blocking I/O (use `ReentrantLock` to prevent carrier pinning).
- **Docs:** For JDK APIs or version-specific language features, query Context7 when available, otherwise `https://docs.oracle.com/en/java/javase/<JAVA_VERSION>/`.
