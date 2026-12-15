# Build & Test Command Setup (Maven / Gradle)

`jvm-implement`, `jvm-review`, and `jvm-reviewer` discover how to build and test a repository (plus languages and pinned JVM/Spring versions) via `../jvm-gates/scripts/build-commands.sh`.

## Resolution order

1. **Repository docs (preferred):** `AGENTS.md`, then `CLAUDE.md` — any line referencing `mvnw`, `mvn`, `gradlew`, or `gradle` is extracted with its nearest Markdown heading so the agent can distinguish a fast unit check from a full integration gate.
2. **Auto-detection fallback:** if neither doc lists build commands, `build-commands.sh` inspects the repo root:
   - `./mvnw` or `pom.xml` → Maven (`./mvnw test`, `./mvnw verify`)
   - `./gradlew` or `build.gradle.kts` / `build.gradle` → Gradle (`./gradlew test`, `./gradlew check`)
3. **Fail closed:** if neither docs nor a recognized build file exist, it exits `3` (`BLOCKED`) rather than guessing.

## Recommended `AGENTS.md` snippet

Document your exact commands when the repo uses custom profiles, Testcontainers flags, or multi-module selectors.

### Maven

```markdown
## Build & Test
- Fast unit test: `./mvnw test -Dtest=OrderServiceTest`
- Full suite (unit + integration): `./mvnw verify -Pintegration-tests`
```

### Gradle

```markdown
## Build & Test
- Fast unit test: `./gradlew test --tests "*OrderServiceTest*"`
- Full suite (unit + integration): `./gradlew check`
```
