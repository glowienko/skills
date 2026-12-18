---
name: security-audit
description: Audits a JVM/Spring Boot repository read-only for dependency CVEs, hardcoded secrets (working tree and git history), unsafe production config, container hardening, and code-level security risks. Use when asked for a security audit, CVE check, secret scan, or OWASP/Spring Security review. Not for applying dependency upgrades (upgrade-dependencies) or PR code reviews (jvm-review).
compatibility: Requires git and python3; optional trivy or osv-scanner for CVE scanning, and kubectl for live cluster exposure checks.
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/../jvm-gates/scripts/*" *)
metadata:
  glow-requires: jvm-gates, jvm-spring-backend
---

# Security Audit

Read-only security posture audit for Java, Kotlin, and Spring Boot services covering dependencies, secrets (current tree and git history), production config, containers, code patterns, and Kubernetes exposure. Script paths below are relative to this skill's directory.

## Checklist

```markdown
- [ ] 1. Discover stack (`build-commands.sh`) and load `jvm-spring-backend` + `../jvm-spring-backend/references/security.md`
- [ ] 2. Run `security-scan.py --deps --secrets --config --history`
- [ ] 3. Audit production code against `security.md` (authz, injection, deserialization, SSRF, PII logs)
- [ ] 4. Review Kubernetes/Ingress exposure via `../k8s-kubectl/SKILL.md` when Helm/k8s manifests or cluster access exist
- [ ] 5. Emit prioritized report (`BLOCKER` / `WARNING` / `NOTE` with `file:line` and remediation)
```

## Steps

1. **Discover & load security rules.**
   - Run `../jvm-gates/scripts/build-commands.sh --summary` and load `jvm-spring-backend` plus `../jvm-spring-backend/references/security.md` (and language references matching `LANGUAGES`). Record `rules-loaded`.
   Done when `rules-loaded` is recorded.

2. **Mechanical scan.**
   - Run `python3 ../jvm-gates/scripts/security-scan.py --deps --secrets --config --history`.
     - Status lines: `SECURITY: deps PASS|FAIL|SKIP (...)`, `SECURITY: secrets PASS|FAIL (...)`, `SECURITY: config PASS|FAIL (...)`, `SECURITY: history PASS|FAIL|SKIP (...)`.
     - Exit `0`: all checks pass or skip cleanly. Exit `1`: one or more findings. Exit `2`: scan error.
   - Never print raw secret values in the audit output; quote only `file:line` (or `commit <sha8> <file>`) and rule ID.
   - If `SECURITY: deps` reports `SKIP`, note the missing scanner (`trivy` or `osv-scanner`) as a WARNING and continue.
   Done when all four mechanical modules have reported.

3. **Targeted code & container review.** Inspect production source files and Dockerfiles for:
   - **Authorization:** deny-by-default security filter chain, explicit rule per endpoint, 401/403 tests, OAuth2 issuer and audience validation.
   - **Injection:** string-concatenated SQL, JPQL, SpEL, or shell commands (`ProcessBuilder` / `Runtime.exec`).
   - **Untrusted deserialization:** `ObjectInputStream`, polymorphic Jackson `enableDefaultTyping` / `activateDefaultTyping` with open `PolymorphicTypeValidator`, or unsafe YAML `Yaml().load` (enforced on diffs by `jvm-invariant-gate.py` rule `unsafe-deserialization`).
   - **SSRF:** user-controlled URLs or hosts passed into `RestClient`, `WebClient`, `RestTemplate`, or `HttpClient` without an allowlist.
   - **PII & token leakage:** request bodies, Authorization headers, credentials, or personal data written to logs or exception messages.
   - **Container hardening:** non-root `USER`, minimal base image, no embedded secrets in `ENV`/`ARG`.
   Done when every high-risk surface in the repository has been inspected.

4. **Cluster exposure (when applicable).**
   - If the repository contains Helm charts, Kubernetes manifests, or Cilium policies (or the user asks about live cluster exposure), read `../k8s-kubectl/SKILL.md` and run its read-only Ingress, Cilium, and Spring Security exposure checks.
   Done when exposure findings are captured or marked `N/A (no k8s manifests)`.

5. **Report.**
   - Emit the structured report below. Keep the audit strictly read-only; point dependency BLOCKERs to `/glow:upgrade-dependencies security` and code/config fixes to `/glow:jvm-implement`.
   Done when every finding has severity, `file:line`, and a concrete fix.

## Report format

```markdown
## Mechanical scans
<verbatim SECURITY: deps / secrets / config / history lines>

## Findings
- **BLOCKER** `<file:line>` — <issue> → <remediation>
- **WARNING** `<file:line>` — <issue> → <remediation>
- **NOTE** `<file:line>` — <issue> → <remediation>

## Exposure review
<k8s-kubectl summary or N/A>

## Recommended next actions
- Dependency CVEs: `/glow:upgrade-dependencies security`
- Code/config fixes: `/glow:jvm-implement`
```
