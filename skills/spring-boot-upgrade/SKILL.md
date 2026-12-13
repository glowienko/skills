---
name: spring-boot-upgrade
description: Upgrades a Spring Boot Maven or Gradle service across patch, minor, or major versions using Spring's live release notes, migration guides, and configuration changelogs. Use when upgrading Spring Boot to a newer minor or major version (e.g., 3.x to 4.x). Not for general third-party dependency bumps or CVE patching (upgrade-dependencies).
compatibility: Requires git, python3, and Maven or Gradle. Internet access (or cached wiki) for Spring Boot wiki release notes.
argument-hint: '<target version, e.g. 4.0 or latest>'
disable-model-invocation: true
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/scripts/*" *) Bash("${CLAUDE_SKILL_DIR}/../jvm-gates/scripts/*" *)
metadata:
  glow-requires: jvm-gates, jvm-spring-backend
---

# Spring Boot Upgrade

Upgrades a Spring Boot repository hop-by-hop from its detected version to a target version using Spring's own wiki release notes, migration guides, and configuration changelogs. Script paths below are relative to this skill's directory.

## Checklist

```markdown
- [ ] 1. Discover stack, load `jvm-spring-backend` rules, and generate the hop plan (`boot-upgrade-plan.py`)
- [ ] 2. Present per-hop plan (`APPLIES` / `REVIEW`) and get user go
- [ ] 3. Execute each hop in its own commit (parent/BOM bump, property renames, migrator check, optional OpenRewrite, tests + `jvm-gates`)
- [ ] 4. Verify final proof (`jvm-gates`, 0 deprecated keys in `spring-props-gate`, every `REVIEW` item resolved)
- [ ] 5. Hand off Kotlin/Java/Gradle and third-party bumps to `../upgrade-dependencies/SKILL.md`
```

## Steps

1. **Discover & plan.**
   - Run `../jvm-gates/scripts/build-commands.sh --summary` and load `jvm-spring-backend` plus references matching `LANGUAGES` and `STACK_HINTS` (record `rules-loaded`).
   - Run `python3 scripts/boot-upgrade-plan.py --repo . --to <target|latest>` (add `--json` when parsing programmatically).
     - Status line: `BOOT-UPGRADE-PLAN: <from> -> <to> | hops: <N> | applies: <A> | review: <R> | na: <N>`
     - Exit `0`: plan ready. Exit `2`: missing Boot version, invalid target, or offline with no cached wiki (`${XDG_CACHE_HOME:-~/.cache}/glow/spring-boot.wiki`).
   - Check Context7 availability (`resolve-library-id` / `query-docs`). Record `context7: available|unavailable`.
   Done when `rules-loaded`, `context7`, and the per-hop plan are captured.

2. **Human approval gate.**
   - Present the hop path (`cur.latest -> next minor -> major ... -> target`), every `APPLIES` item (config renames/removals, removed features/starters with `file:line`), and every `REVIEW` item (default changes).
   - Wait for explicit user approval before editing build or config files.
   Done when the user approves the upgrade plan.

3. **Execute one hop per commit.** For each hop in order:
   - Bump the Spring Boot parent/BOM/plugin version and apply every `APPLIES` property rename or starter change for that hop.
   - Verify target-version APIs, starter renames, and optional OpenRewrite recipe names (`UpgradeSpringBoot_X_Y`) via Context7 (`version` = hop version) before editing code.
   - Temporarily add `org.springframework.boot:spring-boot-properties-migrator` as `runtime` (Maven) or `runtimeOnly` (Gradle), run the test suite once to catch any runtime-bound legacy properties, apply reported renames, then remove the migrator dependency.
   - Run the full build and test command from `build-commands.sh`, then run `../jvm-gates/scripts/jvm-gates.sh --base HEAD` (or `--base HEAD~1` after committing) and `python3 ../jvm-gates/scripts/spring-props-gate.py --all`.
   - Commit the green hop before starting the next hop.
   Done when every hop has a green build, passing tests, and passing `jvm-gates`.

4. **Final proof & hand-off.**
   - Confirm `python3 ../jvm-gates/scripts/spring-props-gate.py --all` reports `0` deprecated keys and `python3 ../jvm-gates/scripts/test-proof.py` exits `0` with `fresh: yes`.
   - Account for every `REVIEW` item (default changed) with either a code/config adjustment or an explicit rationale.
   - For remaining Kotlin, Java, Gradle, or third-party dependency bumps, direct the user to `/glow:upgrade-dependencies all` (or read `../upgrade-dependencies/SKILL.md` only if the user asks to continue).
   Done when the report below is complete.

## Hand-off format

```markdown
## Upgrade summary
- Path: `<from> -> <to>` (<N> commits)
- rules-loaded: <list>
- context7: available|unavailable | docs-verified: <items>

## Verification
<verbatim jvm-gates.sh, spring-props-gate.py --all, and test-proof.py lines>

## Resolved REVIEW items
- <key/section>: <action or rationale>

## Next
- Run `/glow:upgrade-dependencies all` for remaining third-party, Kotlin, Java, or Gradle updates.
```
