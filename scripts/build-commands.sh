#!/usr/bin/env bash
# build-commands.sh — discover build commands, languages, and pinned JVM/Spring versions for a Maven or Gradle repo.
# 1. Checks AGENTS.md then CLAUDE.md for documented build/test commands (source of truth).
# 2. Falls back to auto-detecting Maven (./mvnw, pom.xml) or Gradle (./gradlew, build.gradle[.kts]).
# 3. Emits LANGUAGES and best-effort JAVA_VERSION / KOTLIN_VERSION / SPRING_BOOT_VERSION from build files.
# Exit 0 on discovery, exit 3 when neither documented commands nor a known build file exist.
set -euo pipefail

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  sed -n '2,6p' "$0" | sed 's/^# \{0,1\}//'
  exit 0
fi

root="${1:-$(git rev-parse --show-toplevel 2>/dev/null || pwd)}"
[[ -d "$root" ]] || { echo "ERROR: directory not found: $root" >&2; exit 2; }

detect_tool() {
  if [[ -f "$root/mvnw" || -f "$root/pom.xml" ]]; then
    echo "maven"
  elif [[ -f "$root/gradlew" || -f "$root/build.gradle.kts" || -f "$root/build.gradle" ]]; then
    echo "gradle"
  else
    echo "unknown"
  fi
}

detect_languages() {
  local has_java=0 has_kotlin=0
  if [[ -d "$root/src/main/kotlin" || -d "$root/src/test/kotlin" ]]; then
    has_kotlin=1
  elif find "$root" -maxdepth 4 \( -path '*/src/main/kotlin' -o -path '*/src/test/kotlin' \) -type d -print -quit 2>/dev/null | grep -q .; then
    has_kotlin=1
  elif [[ -d "$root/src" ]] && find "$root/src" -maxdepth 6 -name '*.kt' -print -quit 2>/dev/null | grep -q .; then
    has_kotlin=1
  elif [[ -f "$root/pom.xml" ]] && grep -qE 'kotlin-maven-plugin|kotlin-stdlib' "$root/pom.xml" 2>/dev/null; then
    has_kotlin=1
  elif [[ -f "$root/build.gradle.kts" || -f "$root/build.gradle" ]] && grep -qE 'org\.jetbrains\.kotlin|kotlin\("jvm"\)' "$root"/build.gradle* 2>/dev/null; then
    has_kotlin=1
  fi

  if [[ -d "$root/src/main/java" || -d "$root/src/test/java" ]]; then
    has_java=1
  elif find "$root" -maxdepth 4 \( -path '*/src/main/java' -o -path '*/src/test/java' \) -type d -print -quit 2>/dev/null | grep -q .; then
    has_java=1
  elif [[ -d "$root/src" ]] && find "$root/src" -maxdepth 6 -name '*.java' -print -quit 2>/dev/null | grep -q .; then
    has_java=1
  fi

  if [[ "$has_java" -eq 1 && "$has_kotlin" -eq 1 ]]; then
    echo "java,kotlin"
  elif [[ "$has_kotlin" -eq 1 ]]; then
    echo "kotlin"
  elif [[ "$has_java" -eq 1 ]]; then
    echo "java"
  else
    echo "unknown"
  fi
}

resolve_m2_pom() {
  local g="$1" a="$2" v="$3"
  local adir="$HOME/.m2/repository/${g//.//}/$a"
  local exact="$adir/$v/$a-$v.pom"
  if [[ -f "$exact" ]]; then
    echo "$exact"
    return 0
  fi
  # Fall back to highest cached same-major.minor POM in ~/.m2 (e.g. 2026.4.4 -> 2026.4.3)
  if [[ "$v" =~ ^([0-9]+\.[0-9]+)\. && -d "$adir" ]]; then
    local prefix="${BASH_REMATCH[1]}."
    local best="" d ver
    for d in "$adir"/"$prefix"*; do
      [[ -d "$d" ]] || continue
      ver="$(basename "$d")"
      [[ -f "$d/$a-$ver.pom" ]] && best="$d/$a-$ver.pom"
    done
    if [[ -n "$best" ]]; then
      echo "$best"
      return 0
    fi
  fi
  return 1
}

pom_boot_version_walk() {
  local cur_pom="$1"
  local hop=0 ver="" parent_gav="" g a v
  while [[ "$hop" -lt 6 && -f "$cur_pom" ]]; do
    ver=$(awk '
      /<artifactId>spring-boot-(starter-parent|dependencies)<\/artifactId>/ { found=1; next }
      found && /<version>/ {
        sub(/.*<version>/, ""); sub(/<\/version>.*/, ""); gsub(/[[:space:]]/, "");
        if ($0 !~ /^\$\{/) { print; exit }
      }
      found && /<\/(parent|dependency)>/ { found=0 }
      /<spring-boot\.version>/ {
        sub(/.*<spring-boot\.version>/, ""); sub(/<\/spring-boot\.version>.*/, ""); gsub(/[[:space:]]/, "");
        if ($0 !~ /^\$\{/) { print; exit }
      }
    ' "$cur_pom")
    if [[ -n "$ver" ]]; then
      echo "$ver"
      return 0
    fi
    parent_gav=$(awk '
      /<parent>/ { in_p=1 }
      in_p && /<groupId>/ { sub(/.*<groupId>/, ""); sub(/<\/groupId>.*/, ""); gsub(/[[:space:]]/, ""); g=$0 }
      in_p && /<artifactId>/ { sub(/.*<artifactId>/, ""); sub(/<\/artifactId>.*/, ""); gsub(/[[:space:]]/, ""); a=$0 }
      in_p && /<version>/ { sub(/.*<version>/, ""); sub(/<\/version>.*/, ""); gsub(/[[:space:]]/, ""); v=$0 }
      in_p && /<\/parent>/ { if (g != "" && a != "" && v != "" && v !~ /^\$\{/) print g " " a " " v; exit }
    ' "$cur_pom")
    [[ -n "$parent_gav" ]] || break
    read -r g a v <<<"$parent_gav"
    cur_pom="$(resolve_m2_pom "$g" "$a" "$v" || true)"
    hop=$((hop + 1))
  done
  return 0
}

detect_versions() {
  local java_ver="" kotlin_ver="" boot_ver=""
  local pom="$root/pom.xml"
  local gradle_file=""
  [[ -f "$root/build.gradle.kts" ]] && gradle_file="$root/build.gradle.kts"
  [[ -z "$gradle_file" && -f "$root/build.gradle" ]] && gradle_file="$root/build.gradle"
  local catalog="$root/gradle/libs.versions.toml"

  if [[ -f "$pom" ]]; then
    java_ver=$(awk '/<(java\.version|maven\.compiler\.release|maven\.compiler\.source)>/{sub(/.*<(java\.version|maven\.compiler\.release|maven\.compiler\.source)>/,""); sub(/<\/[^>]+>.*/,""); gsub(/[[:space:]]/,""); print; exit}' "$pom")
    kotlin_ver=$(awk '/<kotlin\.version>/{sub(/.*<kotlin\.version>/,""); sub(/<\/kotlin\.version>.*/,""); gsub(/[[:space:]]/,""); print; exit}' "$pom")
    boot_ver=$(pom_boot_version_walk "$pom")
  fi

  if [[ -n "$gradle_file" ]]; then
    [[ -z "$java_ver" ]] && java_ver=$(sed -nE 's/.*(JavaLanguageVersion\.of|jvmToolchain)\(([0-9]+)\).*/\2/p; s/.*sourceCompatibility[[:space:]]*=[[:space:]]*JavaVersion\.VERSION_([0-9_]+).*/\1/p' "$gradle_file" | awk 'NR==1 { gsub(/_/, "."); print }')
    [[ -z "$kotlin_ver" ]] && kotlin_ver=$(sed -nE 's/.*(kotlin\("jvm"\)|org\.jetbrains\.kotlin\.jvm)["'\'')[:space:]]+version[[:space:]]+["'\'']([^"'\'']+)["'\''].*/\2/p' "$gradle_file" | awk 'NR==1 { print }')
    [[ -z "$boot_ver" ]] && boot_ver=$(sed -nE 's/.*org\.springframework\.boot["'\'')[:space:]]+version[[:space:]]+["'\'']([^"'\'']+)["'\''].*/\1/p' "$gradle_file" | awk 'NR==1 { print }')
  fi

  if [[ -f "$catalog" ]]; then
    [[ -z "$kotlin_ver" ]] && kotlin_ver=$(sed -nE 's/^[[:space:]]*kotlin[[:space:]]*=[[:space:]]*["'\'']([^"'\'']+)["'\''].*/\1/p' "$catalog" | awk 'NR==1 { print }')
    [[ -z "$boot_ver" ]] && boot_ver=$(sed -nE 's/^[[:space:]]*spring[-_]?[bB]oot[[:space:]]*=[[:space:]]*["'\'']([^"'\'']+)["'\''].*/\1/p' "$catalog" | awk 'NR==1 { print }')
  fi

  if [[ -z "$java_ver" && -f "$root/.java-version" ]]; then
    java_ver=$(awk 'NR==1 { gsub(/[[:space:]]/, ""); print }' "$root/.java-version")
  elif [[ -z "$java_ver" && -f "$root/.sdkmanrc" ]]; then
    java_ver=$(sed -nE 's/^java=([0-9]+(\.[0-9]+)*).*/\1/p' "$root/.sdkmanrc" | awk 'NR==1 { print }')
  fi

  [[ -n "$java_ver" ]] && echo "JAVA_VERSION=$java_ver"
  [[ -n "$kotlin_ver" ]] && echo "KOTLIN_VERSION=$kotlin_ver"
  [[ -n "$boot_ver" ]] && echo "SPRING_BOOT_VERSION=$boot_ver"
  return 0
}

tool="$(detect_tool)"
langs="$(detect_languages)"

for doc in AGENTS.md CLAUDE.md; do
  f="$root/$doc"
  [[ -f "$f" ]] || continue
  out=$(awk -v doc="$doc" '
    /^[[:space:]]*(```|~~~)/ { fence=!fence; next }
    !fence && /^#+ / { heading=$0 }
    /(^|[`[:space:]])((\.\/)?mvnw?|(\.\/)?gradlew?)[[:space:]]/ {
      if (heading != last) { print doc ": " heading; last = heading }
      print "  " $0
      n++
    }
    END { exit n == 0 }' "$f") || continue
  echo "BUILD_TOOL=$tool"
  echo "LANGUAGES=$langs"
  detect_versions
  echo "SOURCE=$doc"
  echo "$out"
  exit 0
done

case "$tool" in
  maven)
    cmd="mvn"
    [[ -x "$root/mvnw" || -f "$root/mvnw" ]] && cmd="./mvnw"
    echo "BUILD_TOOL=maven"
    echo "LANGUAGES=$langs"
    detect_versions
    echo "SOURCE=auto-detected"
    echo "  # Targeted test: $cmd test -Dtest=<TestClass>"
    echo "  # Unit tests:    $cmd test"
    echo "  # Full verify:   $cmd verify"
    exit 0
    ;;
  gradle)
    cmd="gradle"
    [[ -x "$root/gradlew" || -f "$root/gradlew" ]] && cmd="./gradlew"
    echo "BUILD_TOOL=gradle"
    echo "LANGUAGES=$langs"
    detect_versions
    echo "SOURCE=auto-detected"
    echo "  # Targeted test: $cmd test --tests \"*<TestClass>*\""
    echo "  # Unit tests:    $cmd test"
    echo "  # Full check:    $cmd check"
    exit 0
    ;;
  *)
    echo "BLOCKED: no build commands documented in $root/AGENTS.md or CLAUDE.md, and no pom.xml or build.gradle(.kts) found." >&2
    exit 3
    ;;
esac
