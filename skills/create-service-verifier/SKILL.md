---
name: create-service-verifier
description: Scaffolds repo-local deterministic gates and ArchUnit/Konsist architecture tests for a JVM service. Use once when setting up fast, full, E2E, and container verification; not for running reviews (jvm-review).
compatibility: Requires git, bash, python3, and Maven or Gradle (optional Docker for verify-docker.sh).
disable-model-invocation: true
argument-hint: <service-name> [--freeze]
---

# Create Service Verifier

Generate a self-contained verification suite in the service repository. Set `S=<skill-dir>/../scripts` (flat install) or `<skill-dir>/../../scripts` (plugin / repo checkout).

1. **Discover service shape.** Run `$S/build-commands.sh`; record `LANGUAGES`, build/test commands, base package from the application entry point, Spring Modulith dependency, `Dockerfile` / compose files, health endpoint (default `/actuator/health`), and integration/E2E profiles. Done when all are known.
2. **Prove architecture gates.** If no `*ArchitectureTest` exists, add the matching ArchUnit (`java`) or Konsist + ArchUnit (`kotlin`) test dependencies and run `python3 <skill-dir>/scripts/scaffold-arch-test.py --lang <java|kotlin> --base-pkg <pkg> --out src/test/<lang>/<pkg-path>/<Service>ArchitectureTest.<ext> [--modulith]` (use `--lang kotlin` for Kotlin or mixed `java,kotlin` repos, `--lang java` for Java-only). Adapt package patterns to the repo's layout and trim rules/imports for unused frameworks (e.g. JPA or Web). Add a temporary compilable domain→outbound-adapter violation, run only the architecture test, and require failure; remove it and require green. For brownfield ratcheting (`--freeze`), re-run generation with `--freeze` only after this red/green proof, bootstrap the store once with `-Darchunit.freeze.store.default.allowStoreCreation=true` (or set it back to `false` in `src/test/resources/archunit.properties` afterward), and commit the store. Done when the final test is green.
3. **Generate plain repo scripts** under `scripts/` with `set -euo pipefail`, executable bits, and paths resolved from their own location (allow a `SCRIPTS_DIR` override for `$S` and fail closed when missing):
   - `verify.sh [--fast] [--base REF]`: `--fast` runs unit tests plus targeted `*ArchitectureTest`, `$S/test-proof.py`, `$S/jvm-invariant-gate.py --base <REF>`, `$S/spring-props-gate.py --base <REF>`, and `$S/verify-drift.sh --all`; full runs the complete build/integration suite plus those gates and Kotlin `$S/static-gate.py --base <REF>`.
   - `run-e2e-proof.sh`: boot the real harness, exercise critical HTTP/Kafka/DB entry points, require health `200`, emit `E2E: PASS|FAIL`, and clean up in an `EXIT` trap.
   - `verify-docker.sh` when a Dockerfile exists: build/run on an ephemeral port; verify health, critical responses (not SPA fallbacks), and non-root execution; clean up in an `EXIT` trap.
   - `preflight.sh [--base REF]`: docs/tests → fast; production/API/config/migrations → full + E2E; image/build/compose changes → add Docker verification.
   - Append a concise `AGENTS.md` command table for these scripts requiring verbatim outputs (these plain `scripts/` files and `AGENTS.md` are the entire generated surface).
   Done when `bash -n` passes for every script, invalid input fails closed, and `verify.sh --fast` exits `0`.

## Hand-off

Report the generated paths, the red→green architecture test proof, and the verbatim `verify.sh --fast` output.
