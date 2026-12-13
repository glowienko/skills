---
name: create-service-verifier
description: Scaffolds repo-local deterministic verification scripts (verify.sh, run-e2e-proof.sh, verify-docker.sh, preflight.sh) and ArchUnit/Konsist architecture tests for a JVM service.
compatibility: Requires git, bash, python3, and Maven or Gradle (optional Docker for verify-docker.sh).
disable-model-invocation: true
argument-hint: <service-name> [--freeze]
---

# Create Service Verifier

Set `S=<skill-dir>/../scripts` (flat install) or `<skill-dir>/../../scripts` (plugin / repo checkout).

1. **Discover service shape.** Run `$S/build-commands.sh`; record `LANGUAGES`, build/test commands, base package from the application entry point, Spring Modulith dependency, `Dockerfile` / compose files, health endpoint (default `/actuator/health`), and integration/E2E profiles. Done when every item is recorded from the repo or marked `N/A`.
2. **Prove architecture gates (red → green).** When no `*ArchitectureTest` exists:
   - Add ArchUnit (`java`) or Konsist + ArchUnit (`kotlin`) test dependencies and run `python3 <skill-dir>/scripts/scaffold-arch-test.py --lang <java|kotlin> --base-pkg <pkg> --out src/test/<lang>/<pkg-path>/<Service>ArchitectureTest.<ext> [--modulith]` (`kotlin` for Kotlin or mixed `java,kotlin`; `java` for Java-only).
   - Adapt package patterns to the repo layout and trim rules/imports for unused frameworks (e.g. JPA or Web).
   - Inject a temporary compilable domain→outbound-adapter violation, run only `*ArchitectureTest` to confirm **red**, revert it, and confirm **green**.
   - With `--freeze` (brownfield ratcheting), regenerate with `--freeze` after the red → green proof, bootstrap once with `-Darchunit.freeze.store.default.allowStoreCreation=true` (resetting to `false` in `src/test/resources/archunit.properties` afterward), and commit the store.
   Done when an existing `*ArchitectureTest` exits `0`, or the new one failed red, reverted cleanly, and exits `0` (with the freeze store committed when `--freeze`).
3. **Generate repo scripts** under `scripts/` (`set -euo pipefail`, `chmod +x`, paths resolved from script location, `SCRIPTS_DIR` override for `$S` failing closed when missing):
   - `verify.sh [--fast] [--base REF]`: `--fast` runs unit tests plus targeted `*ArchitectureTest`, `$S/test-proof.py`, `$S/jvm-invariant-gate.py --base <REF>`, `$S/spring-props-gate.py --base <REF>`, and `$S/verify-drift.sh --all`; full runs the complete build/integration suite plus `$S/jvm-gates.sh --base <REF>` (includes `verify-drift.sh --all`).
   - `run-e2e-proof.sh`: boot the real harness, exercise critical HTTP/Kafka/DB entry points, require health `200`, emit `E2E: PASS|FAIL`, and clean up in an `EXIT` trap.
   - `verify-docker.sh` (when `Dockerfile` exists): build/run on an ephemeral port; verify health `200`, critical endpoints' status and `Content-Type`, and non-root UID; clean up in an `EXIT` trap.
   - `preflight.sh [--base REF]`: docs/tests → fast; production/API/config/migrations → full + E2E; image/build/compose changes → add Docker verification.
   - Document a concise command table in `AGENTS.md` requiring verbatim outputs. Limit generated files to `scripts/` and `AGENTS.md`.
   Done when `bash -n` passes for every script, each exits non-zero on an unknown flag or invalid `--base`, `verify.sh --fast` exits `0`, and `AGENTS.md` lists every generated script.

## Hand-off

Report the generated paths, the red → green `*ArchitectureTest` proof, and the verbatim `verify.sh --fast` output.
