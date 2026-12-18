---
name: scaffold-architecture-tests
description: Scaffolds red-proven ArchUnit/Konsist architecture tests and a thin repo-local verify.sh wrapper for a JVM service. Use when adding mechanical hexagonal/layer boundary tests to a Java or Kotlin repo. Not for turning a specific defect into a gate (harden-harness).
compatibility: Requires git, bash, python3, and Maven or Gradle.
disable-model-invocation: true
argument-hint: '<service-name> [--freeze]'
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/scripts/*" *) Bash("${CLAUDE_SKILL_DIR}/../jvm-gates/scripts/*" *)
metadata:
  glow-requires: jvm-gates
---

# Scaffold Architecture Tests

Generates a red-proven `*ArchitectureTest` (ArchUnit for Java; Konsist + ArchUnit for Kotlin) and a single thin `scripts/verify.sh` delegating to `jvm-gates.sh`. Script paths below are relative to this skill's directory.

## Checklist

```markdown
- [ ] 1. Discover service shape (`../jvm-gates/scripts/build-commands.sh`)
- [ ] 2. Scaffold `*ArchitectureTest` and prove red -> green (and freeze store if `--freeze`)
- [ ] 3. Generate thin `scripts/verify.sh` and document it in `AGENTS.md`
```

## Steps

1. **Discover service shape.** Run `../jvm-gates/scripts/build-commands.sh`; record `LANGUAGES`, build/test commands, base package from the application entry point, and whether Spring Modulith is present (`STACK_HINTS`). Done when each item is confirmed from the repo or marked `N/A`.
2. **Prove architecture gates (red → green).** When no `*ArchitectureTest` exists:
   - Add ArchUnit (`java`) or Konsist + ArchUnit (`kotlin`) test dependencies (verify pinned coordinates via Context7 / build files).
   - Run:
     ```bash
     python3 scripts/scaffold-arch-test.py --lang <java|kotlin> --base-pkg <pkg> \
       --out src/test/<lang>/<pkg-path>/<Service>ArchitectureTest.<ext> [--modulith]
     ```
     Use `kotlin` for Kotlin or mixed `java,kotlin`; `java` for Java-only.
   - Adapt package patterns to the repo layout and remove rules for unused frameworks.
   - Inject a temporary compilable domain→outbound-adapter violation, run only `*ArchitectureTest` to confirm **red**, revert it, and confirm **green**.
   - With `--freeze` (brownfield ratcheting), regenerate with `--freeze` after the red → green proof, bootstrap once with `-Darchunit.freeze.store.default.allowStoreCreation=true` (resetting to `false` in `src/test/resources/archunit.properties` afterward), and commit the freeze store.
   Done when `*ArchitectureTest` failed red on the injected violation, reverted cleanly, and exits `0`.
3. **Generate `scripts/verify.sh` & document.**
   - Create a single executable `scripts/verify.sh [--fast] [--base REF]` (`set -euo pipefail`) that runs the repo's targeted (`--fast`) or full test command and delegates gate checks to `jvm-gates.sh` (with `GLOW_GATES_DIR` override failing closed when missing).
   - Document `scripts/verify.sh` in the repository's `AGENTS.md` build/test table.
   Done when `bash -n scripts/verify.sh` passes, unknown flags exit non-zero, and `scripts/verify.sh --fast` exits `0`.

## Hand-off

Report the generated paths, the red → green `*ArchitectureTest` proof, and the verbatim `scripts/verify.sh --fast` output.
