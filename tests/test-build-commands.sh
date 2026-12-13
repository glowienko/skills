#!/usr/bin/env bash
# Deterministic tests for scripts/build-commands.sh (Maven + Gradle discovery).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SCRIPT="$REPO_ROOT/skills/jvm-gates/scripts/build-commands.sh"

TMP="$(mktemp -d "${TMPDIR:-/tmp}/test-build-cmds.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

passed=0
failed=0

assert_match() {
  local name="$1" expected_rc="$2" expected_str="$3" dir="$4"
  local out rc=0
  out="$("$SCRIPT" "$dir" 2>&1)" || rc=$?
  if [[ "$rc" -eq "$expected_rc" && "$out" == *"$expected_str"* ]]; then
    echo "ok - $name"
    passed=$((passed + 1))
  else
    echo "FAIL - $name (rc=$rc expected $expected_rc, expected '$expected_str')" >&2
    echo "$out" >&2
    failed=$((failed + 1))
  fi
}

# 1. Documented Maven in AGENTS.md
D1="$TMP/maven-doc"
mkdir -p "$D1"
touch "$D1/pom.xml" "$D1/mvnw"
cat > "$D1/AGENTS.md" <<'EOF'
## Build
- Full gate: `./mvnw verify -Pintegration`
EOF
assert_match "reads documented Maven commands from AGENTS.md" 0 "SOURCE=AGENTS.md" "$D1"
assert_match "extracts exact Maven command" 0 "./mvnw verify -Pintegration" "$D1"

# 2. Documented Gradle in CLAUDE.md
D2="$TMP/gradle-doc"
mkdir -p "$D2"
touch "$D2/build.gradle.kts" "$D2/gradlew"
cat > "$D2/CLAUDE.md" <<'EOF'
## Tests
- Run checks: `./gradlew check --no-daemon`
EOF
assert_match "reads documented Gradle commands from CLAUDE.md" 0 "BUILD_TOOL=gradle" "$D2"
assert_match "extracts exact Gradle command" 0 "./gradlew check --no-daemon" "$D2"

# 3. Auto-detect undocumented Maven
D3="$TMP/maven-auto"
mkdir -p "$D3"
touch "$D3/pom.xml" "$D3/mvnw"
assert_match "auto-detects undocumented Maven repo" 0 "SOURCE=auto-detected" "$D3"
assert_match "suggests ./mvnw verify" 0 "./mvnw verify" "$D3"

# 4. Auto-detect undocumented Gradle
D4="$TMP/gradle-auto"
mkdir -p "$D4"
touch "$D4/build.gradle.kts" "$D4/gradlew"
assert_match "auto-detects undocumented Gradle repo" 0 "BUILD_TOOL=gradle" "$D4"
assert_match "suggests ./gradlew check" 0 "./gradlew check" "$D4"

# 5. Empty repo fails closed with exit 3
D5="$TMP/empty"
mkdir -p "$D5"
assert_match "fails closed with exit 3 when no build tool found" 3 "BLOCKED:" "$D5"

# 6. Detects Maven languages + pinned Java/Kotlin/Spring Boot versions
D6="$TMP/maven-versions"
mkdir -p "$D6/src/main/kotlin" "$D6/src/main/java"
touch "$D6/mvnw"
cat > "$D6/pom.xml" <<'EOF'
<project>
  <parent>
    <groupId>org.springframework.boot</groupId>
    <artifactId>spring-boot-starter-parent</artifactId>
    <version>3.4.2</version>
  </parent>
  <properties>
    <java.version>21</java.version>
    <kotlin.version>2.1.10</kotlin.version>
  </properties>
</project>
EOF
assert_match "detects mixed java,kotlin languages" 0 "LANGUAGES=java,kotlin" "$D6"
assert_match "detects Maven JAVA_VERSION" 0 "JAVA_VERSION=21" "$D6"
assert_match "detects Maven KOTLIN_VERSION" 0 "KOTLIN_VERSION=2.1.10" "$D6"
assert_match "detects Maven SPRING_BOOT_VERSION" 0 "SPRING_BOOT_VERSION=3.4.2" "$D6"

# 7. Detects Gradle Kotlin + Spring Boot versions
D7="$TMP/gradle-versions"
mkdir -p "$D7/src/main/kotlin"
touch "$D7/gradlew"
cat > "$D7/build.gradle.kts" <<'EOF'
plugins {
    kotlin("jvm") version "2.1.0"
    id("org.springframework.boot") version "3.4.1"
}
kotlin {
    jvmToolchain(21)
}
EOF
assert_match "detects Kotlin-only language" 0 "LANGUAGES=kotlin" "$D7"
assert_match "detects Gradle JAVA_VERSION from jvmToolchain" 0 "JAVA_VERSION=21" "$D7"
assert_match "detects Gradle KOTLIN_VERSION" 0 "KOTLIN_VERSION=2.1.0" "$D7"
assert_match "detects Gradle SPRING_BOOT_VERSION" 0 "SPRING_BOOT_VERSION=3.4.1" "$D7"

# 8. Multi-module Maven language detection + parent POM walk with same-minor fallback in ~/.m2
D8="$TMP/maven-parent-walk"
FAKE_HOME="$TMP/fake-home"
mkdir -p "$D8/service/src/main/kotlin" "$FAKE_HOME/.m2/repository/com/acme/acme-parent/2026.4.3"
cat > "$FAKE_HOME/.m2/repository/com/acme/acme-parent/2026.4.3/acme-parent-2026.4.3.pom" <<'EOF'
<project>
  <parent>
    <groupId>org.springframework.boot</groupId>
    <artifactId>spring-boot-starter-parent</artifactId>
    <version>4.1.2</version>
  </parent>
</project>
EOF
cat > "$D8/pom.xml" <<'EOF'
<project>
  <parent>
    <groupId>com.acme</groupId>
    <artifactId>acme-parent</artifactId>
    <version>2026.4.4</version>
  </parent>
</project>
EOF
assert_match "detects multi-module Kotlin language" 0 "LANGUAGES=kotlin" "$D8"
out_m2="$(HOME="$FAKE_HOME" "$SCRIPT" "$D8" 2>&1)"
if [[ "$out_m2" == *"SPRING_BOOT_VERSION=4.1.2"* ]]; then
  echo "ok - resolves SPRING_BOOT_VERSION via ~/.m2 parent POM same-minor fallback"
  passed=$((passed + 1))
else
  echo "FAIL - resolves SPRING_BOOT_VERSION via ~/.m2 parent POM same-minor fallback" >&2
  echo "$out_m2" >&2
  failed=$((failed + 1))
fi

# 9. Monorepo Gradle auto-discovery under backend/ (with libs.versions.toml)
D9="$TMP/monorepo-gradle"
mkdir -p "$D9/backend/src/main/java" "$D9/backend/gradle" "$D9/frontend/src"
touch "$D9/backend/gradlew" "$D9/frontend/package.json"
cat > "$D9/backend/build.gradle.kts" <<'EOF'
java {
    toolchain {
        languageVersion = JavaLanguageVersion.of(25)
    }
}
EOF
cat > "$D9/backend/gradle/libs.versions.toml" <<'EOF'
[versions]
spring-boot = "4.1.3"
EOF
assert_match "monorepo Gradle detects BUILD_TOOL=gradle" 0 "BUILD_TOOL=gradle" "$D9"
assert_match "monorepo Gradle detects BUILD_DIR=backend" 0 "BUILD_DIR=backend" "$D9"
assert_match "monorepo Gradle detects LANGUAGES=java" 0 "LANGUAGES=java" "$D9"
assert_match "monorepo Gradle detects JAVA_VERSION=25" 0 "JAVA_VERSION=25" "$D9"
assert_match "monorepo Gradle detects SPRING_BOOT_VERSION=4.1.3" 0 "SPRING_BOOT_VERSION=4.1.3" "$D9"
assert_match "monorepo Gradle emits ./backend/gradlew -p backend check" 0 "./backend/gradlew -p backend check" "$D9"

# 10. Monorepo Gradle with AGENTS.md wrapping verify.sh + format-only gradlew
D10="$TMP/monorepo-gradle-docs"
cp -R "$D9/." "$D10/"
cat > "$D10/AGENTS.md" <<'EOF'
## Commands
- Fast loop: `./scripts/verify.sh --fast`
- Full gate: `./scripts/verify.sh`
- Format: `./backend/gradlew -p backend spotlessApply`
EOF
assert_match "monorepo AGENTS.md sets SOURCE=AGENTS.md" 0 "SOURCE=AGENTS.md" "$D10"
assert_match "monorepo AGENTS.md extracts ./scripts/verify.sh" 0 "./scripts/verify.sh --fast" "$D10"
assert_match "monorepo AGENTS.md appends Gradle test hint when only spotlessApply documented" 0 "./backend/gradlew -p backend check" "$D10"

# 11. Monorepo Maven auto-discovery under services/orders/
D11="$TMP/monorepo-maven"
mkdir -p "$D11/services/orders/src/main/kotlin" "$D11/web/src"
touch "$D11/services/orders/mvnw"
cat > "$D11/services/orders/pom.xml" <<'EOF'
<project>
  <properties>
    <java.version>21</java.version>
    <kotlin.version>2.1.20</kotlin.version>
  </properties>
</project>
EOF
assert_match "monorepo Maven detects BUILD_TOOL=maven" 0 "BUILD_TOOL=maven" "$D11"
assert_match "monorepo Maven detects BUILD_DIR=services/orders" 0 "BUILD_DIR=services/orders" "$D11"
assert_match "monorepo Maven emits nested mvnw -f command" 0 "./services/orders/mvnw -f services/orders/pom.xml verify" "$D11"

echo "$passed tests passed, $failed failed"
[[ "$failed" -eq 0 ]]
