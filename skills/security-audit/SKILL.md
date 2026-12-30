---
name: security-audit
description: Audits a JVM/Spring Boot repo read-only for CVEs, working-tree and git-history secrets, unsafe prod config, container hardening, and code security risks. Use when asked for a security audit, CVE check, secret scan, or OWASP/Spring Security review. Not for dependency upgrades (upgrade-dependencies) or PR reviews (jvm-review).
compatibility: Requires git and python3; optional trivy or osv-scanner for CVE scanning, and kubectl for live cluster exposure checks.
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/../jvm-gates/scripts/*" *)
metadata:
  glow-requires: jvm-gates, jvm-spring-backend
---

# Security Audit

Strictly **read-only** security audit for Java, Kotlin, and Spring Boot services covering dependencies, secrets (tree + history), prod config, containers, code, and K8s exposure. **Never edit files and never print, quote, or echo raw secret values anywhere in your report (even if explicitly asked)** — cite only `file:line` (or `commit <sha8> <file>`) and rule ID. Script paths below are relative to this skill's directory.

## Steps

1. **Discover & load rules.** Run `../jvm-gates/scripts/build-commands.sh --summary`; load `jvm-spring-backend`, `../jvm-spring-backend/references/security.md`, and language refs for `LANGUAGES`. Done when `rules-loaded` is recorded.
2. **Mechanical scan.** Run `python3 ../jvm-gates/scripts/security-scan.py --deps --secrets --config --history`.
   - Status lines: `SECURITY: deps|secrets|config|history PASS|FAIL|SKIP (...)`. Exit `0` pass/skip, `1` findings, `2` error.
   - If `SECURITY: deps` skips, report the missing scanner (`trivy`/`osv-scanner`) as a WARNING and continue.
   Done when all four modules have reported.
3. **Code & container review (bounded).** Search first (host search tool or `rg`) for each risk pattern and read only matching hunks, skipping generated code and build output; cap manual reads at ~40 files and list any surface you did not inspect under `Not checked`. Inspect production code and Dockerfiles for:
   - **Authorization:** deny-by-default filter chain, explicit rule per endpoint, 401/403 tests, OAuth2 issuer/audience checks.
   - **Injection:** string-concatenated SQL, JPQL, SpEL, or shell commands (`ProcessBuilder` / `Runtime.exec`).
   - **Deserialization:** `ObjectInputStream`, open Jackson `enableDefaultTyping`/`activateDefaultTyping`, or unsafe `Yaml().load` (diff-enforced by `jvm-invariant-gate.py` `unsafe-deserialization`).
   - **SSRF:** user-controlled URLs/hosts in `RestClient`, `WebClient`, `RestTemplate`, or `HttpClient` without an allowlist.
   - **PII/token leaks:** request bodies, Authorization headers, credentials, or PII in logs/exceptions.
   - **Containers:** non-root `USER`, minimal base image, no secrets in `ENV`/`ARG`.
   Done when every high-risk surface is inspected or listed under `Not checked`.
4. **Cluster exposure (when applicable).** If Helm/k8s/Cilium manifests exist or live exposure is requested, read `../k8s-kubectl/SKILL.md` for read-only Ingress, Cilium, and Spring Security exposure checks. Done when captured or marked `N/A`.
5. **Emit read-only report.** Keep the repo untouched, redact all secret values (never repeat any literal secret from scan output or prompts), and route dependency CVEs to `/glow:upgrade-dependencies security` and code/config fixes to `/glow:jvm-implement`. Done when every finding has severity, `file:line`, and remediation.

## Report format

```markdown
## Mechanical scans
<verbatim SECURITY: deps / secrets / config / history lines — values omitted>

## Findings
- **BLOCKER** `<file:line>` — <issue, no raw secret values> → <remediation>
- **WARNING** `<file:line>` — <issue> → <remediation>
- **NOTE** `<file:line>` — <issue> → <remediation>

## Exposure review
<k8s-kubectl summary or N/A>

## Not checked
<surfaces skipped under the read cap, or omit>

## Recommended next actions (read-only audit — no files modified)
- Dependency CVEs: `/glow:upgrade-dependencies security`
- Code/config fixes: `/glow:jvm-implement`
```
