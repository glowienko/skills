---
name: spring-boot-upgrade
description: Upgrades a Spring Boot Maven or Gradle service hop-by-hop across patch, minor, or major versions using Spring's release notes and config changelogs. Use when upgrading Spring Boot (e.g., 3.x to 4.x). Not for general dependency bumps or CVE patching (upgrade-dependencies).
compatibility: Requires git, python3, and Maven or Gradle. Internet access (or cached wiki) for Spring Boot wiki release notes.
argument-hint: '<target version, e.g. 4.0 or latest>'
disable-model-invocation: true
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/scripts/*" *) Bash("${CLAUDE_SKILL_DIR}/../jvm-gates/scripts/*" *)
metadata:
  glow-requires: jvm-gates, jvm-spring-backend
---

# Spring Boot Upgrade

Upgrades a Spring Boot repository **hop-by-hop** (one commit per hop) using Spring's wiki release notes, migration guides, and configuration changelogs. Script paths below are relative to this skill's directory.

## Steps

1. **Discover & plan.**
   - Run `../jvm-gates/scripts/build-commands.sh --summary`; load `jvm-spring-backend` and refs matching `LANGUAGES` + `STACK_HINTS` (record `rules-loaded`).
   - Run `python3 scripts/boot-upgrade-plan.py --repo . --to <target|latest>` (`--json` optional).
     - Status: `BOOT-UPGRADE-PLAN: <from> -> <to> | hops: <N> | applies: <A> | review: <R> | na: <N>`. Exit `0` ready, `2` missing Boot version/invalid target/offline without `${XDG_CACHE_HOME:-~/.cache}/glow/spring-boot.wiki`.
   - Check Context7 availability (`resolve-library-id` / `query-docs`) and record `context7: available|unavailable`. Done when `rules-loaded`, `context7`, and the hop plan are captured.

2. **Human approval gate.** Present the hop path (`cur.latest -> next minor -> major ... -> target`), all `APPLIES` items (`file:line`), and all `REVIEW` default changes. Wait for explicit user approval before editing build or config files. Done when approved.

3. **Execute one hop per commit.** For each hop in order:
   - Bump the Spring Boot parent/BOM/plugin version and apply every `APPLIES` rename/starter change.
   - Verify target-version APIs, starter renames, and optional OpenRewrite recipes (`UpgradeSpringBoot_X_Y`) via Context7 (`version` = hop version).
   - Temporarily add `org.springframework.boot:spring-boot-properties-migrator` (`runtime` / `runtimeOnly`), run tests once to catch runtime-bound legacy keys, apply reported renames, then remove it.
   - Run full build/tests, `../jvm-gates/scripts/jvm-gates.sh --base HEAD` (or `HEAD~1` after commit), and `python3 ../jvm-gates/scripts/spring-props-gate.py --all`, then commit the green hop.
   Done when every hop has a green build, passing tests, and passing `jvm-gates`.

4. **Final proof & hand-off.** Confirm `spring-props-gate.py --all` reports `0` deprecated keys and `test-proof.py` exits `0` (`fresh: yes`). Resolve or justify every `REVIEW` item. Direct remaining Kotlin/Java/Gradle or third-party bumps to `/glow:upgrade-dependencies all` (read `../upgrade-dependencies/SKILL.md` only if asked to continue). Done when the summary below is emitted.

## Hand-off format

```markdown
## Upgrade summary
- Path: `<from> -> <to>` (<N> commits) | rules-loaded: <list> | context7: <status> | docs-verified: <items>

## Verification
<verbatim jvm-gates.sh, spring-props-gate.py --all, and test-proof.py lines>

## Resolved REVIEW items
- <key/section>: <action or rationale>

## Next
- Run `/glow:upgrade-dependencies all` for remaining third-party, Kotlin, Java, or Gradle updates.
```
