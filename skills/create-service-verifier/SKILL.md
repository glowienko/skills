---
name: create-service-verifier
description: Scaffolds a project-local verification skill and deterministic gate scripts for a JVM service. Use once when setting up local fast, full, E2E, and container verification; not for running reviews (jvm-review).
compatibility: Requires git, bash, python3, and Maven or Gradle (optional Docker for verify-docker.sh).
disable-model-invocation: true
argument-hint: <service-name> [--target-dir .agents/skills]
---

# Create Service Verifier

Generate a self-contained, deterministic verification suite for a service repository. Set `S=<skill-dir>/../scripts` (flat install) or `<skill-dir>/../../scripts` (plugin / repo checkout).

1. **Discover service shape.** Run `$S/build-commands.sh` to detect Maven or Gradle and documented commands. Check the repo root for `Dockerfile` / `compose*.yml`, health endpoint path (e.g. `/actuator/health`), and integration/E2E test profiles. Done when build tool, test commands, container files, and health probe are known.
2. **Generate scripts** under `<target-dir>/verify-<service>/scripts/` (default `<target-dir>`: `.agents/skills`), all `set -euo pipefail` and executable:
   - **`verify.sh [--fast] [--base REF]`**:
     - `--fast`: runs unit tests, `$S/test-proof.py`, `$S/jvm-invariant-gate.py --base <REF>`, and `$S/spring-props-gate.py --base <REF>`.
     - Full (default): runs full test + integration suite, `$S/test-proof.py`, `$S/jvm-invariant-gate.py --base <REF>`, `$S/spring-props-gate.py --base <REF>`, and `$S/static-gate.py --base <REF>` (when `.kt`/`.kts` files exist).
   - **`run-e2e-proof.sh`**: boots the service (or compose/Testcontainers harness), exercises real entry points (HTTP/Kafka/DB), verifies health `200`, emits machine-parseable `E2E: PASS|FAIL`, and tears down containers in an `EXIT` trap.
   - **`verify-docker.sh`** (when `Dockerfile` exists): builds the container image, starts it on an ephemeral local port, verifies health and critical endpoints return `200` with expected `Content-Type` (catching SPA-fallback false 200s) and non-root execution, and removes the container in an `EXIT` trap.
   - **`preflight.sh [--base REF]`**: inspects `git diff --name-only <REF>` and dispatches only the matching tier:
     - Docs/tests only → `verify.sh --fast`
     - Production code / migrations / API / config → full `verify.sh` + `run-e2e-proof.sh`
     - `Dockerfile` / build image / compose → adds `verify-docker.sh`
3. **Generate `<target-dir>/verify-<service>/SKILL.md`** (`<= 80` lines):
   - Agent Skills frontmatter with `name: verify-<service>`, `description`, and `metadata:\n  sync_sha: "<git rev-parse HEAD>"`, plus a `## Covered files` markdown list (build files, Dockerfile, entry-point configs) so `$S/verify-drift.sh` passes cleanly.
   - Exact command table (`preflight.sh`, `verify.sh --fast`, `verify.sh`, `run-e2e-proof.sh`, `verify-docker.sh`) and a no-prose hand-off block requiring verbatim script outputs.
4. **Prove before hand-off.**
   - Run `bash -n` on every generated script.
   - Prove each gate fails closed on a synthetic negative case (e.g. invalid `--base` or failing assertion exits non-zero) and log with `$S/evidence-log.sh`.
   - Run `verify.sh --fast` and confirm exit `0`.
   Done when syntax, negative proof, and green `--fast` run all succeed.
