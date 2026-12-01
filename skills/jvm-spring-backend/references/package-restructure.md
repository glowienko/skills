# Package restructure (moves only)

Use when aligning a Kotlin service's packages with ports and adapters without changing behaviour.

## Review first
1. List the files on the branch: `git ls-tree -r --name-only <branch> src`. Compare them with a reference repo if the user names one (`git show origin/main:<path>`, after fetching).
2. Flag these problems: a port sitting under an adapter package; `infrastructure` importing from `adapters`; test packages that don't mirror main; two layout conventions mixed in one repo; business logic (lookups, retries, choosing between candidates) inside an inbound listener. Flag the logic as a follow-up. A moves-only change leaves it where it is.
3. Propose the target tree as a diagram plus a size estimate. Ask before moving anything: flat or per-slice (default: flat), and the package names.

## Move
1. Use `git mv` for every file, main and test alike, so git records renames and the diff stays reviewable.
2. Rewrite the old FQCN prefixes with `sed` over `*.kt` **and `*.yml`**. Kafka `spring.deserializer.*.delegate.class` and `spring.json.*.default.type` hold class FQCNs, and the compiler does not catch them.
3. Add imports to moved tests. Tests that were in the same package as the moved interface or DTO used them without importing, so they break after the move.
4. Delete the empty directories left behind. Then grep for the old package names across `src`, `README`, `docs` and `mkdocs.yml` to confirm none remain.

## Verify, then commit
- Run the CI scripts' commands, not just one profile. `mvn clean prepare-package` runs the unit tests. `mvn clean verify -P integration` runs **only** the ITs. Run any `component` profile too, even when it has 0 tests. Docker is required for Testcontainers.
- Before handing over, show per-class `Tests run:` lines and confirm the reports name the **new** packages. Also show a `find src/{main,test}/kotlin/... -name '*.kt' | sort` tree, plus the domain's imports (`java.*` only).
- Split the work into commits: one per deletion, then one for the moves. Keep `.scratch/` out of the commits.
