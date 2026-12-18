#!/usr/bin/env bash
# build-commands.sh — discover build commands, languages, stack hints, and pinned JVM/Spring versions for a Maven or Gradle repo.
# Usage: build-commands.sh [--summary] [REPO_DIR]
# 1. Discovers Maven (mvnw, pom.xml) or Gradle (gradlew, build.gradle[.kts]) at repo root or nested monorepo dirs.
# 2. Checks AGENTS.md then CLAUDE.md for documented build/test commands (source of truth).
# 3. Emits BUILD_TOOL, optional BUILD_DIR, SPRING_BOOT, LANGUAGES, JAVA/KOTLIN/SPRING_BOOT_VERSION, and STACK_HINTS.
# Exit 0 on discovery, exit 3 when neither documented commands nor a known build file exist.
set -euo pipefail

SUMMARY=0
POS_ROOT=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help)
      sed -n '2,7p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    --summary)
      SUMMARY=1
      shift
      ;;
    --repo)
      POS_ROOT="${2:?--repo requires a path}"
      shift 2
      ;;
    *)
      POS_ROOT="$1"
      shift
      ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="${POS_ROOT:-$(git rev-parse --show-toplevel 2>/dev/null || pwd)}"
root="${root%/}"
root="${root:-/}"
[[ -d "$root" ]] || { echo "ERROR: directory not found: $root" >&2; exit 2; }

build_dir="$root"
rel_build_dir=""

detect_tool_in_dir() {
  local d="$1"
  if [[ -f "$d/mvnw" || -f "$d/pom.xml" ]]; then
    echo "maven"
  elif [[ -f "$d/gradlew" || -f "$d/build.gradle.kts" || -f "$d/build.gradle" ]]; then
    echo "gradle"
  else
    echo "unknown"
  fi
}

discover_build_root() {
  local root_tool
  root_tool="$(detect_tool_in_dir "$root")"
  if [[ "$root_tool" != "unknown" ]]; then
    build_dir="$root"
    rel_build_dir=""
    tool="$root_tool"
    return 0
  fi

  # Monorepo fallback: proactively search nested dirs (up to depth 3) for Maven/Gradle build roots.
  local best_dir="" best_tool="unknown" best_score=999999
  local f dir rel depth slashes t prio score
  while IFS= read -r f; do
    [[ -n "$f" ]] || continue
    dir="$(dirname "$f")"
    rel="${dir#"$root"/}"
    [[ "$rel" == "$dir" ]] && continue
    slashes="${rel//[^\/]/}"
    depth=$(( ${#slashes} + 1 ))
    t="$(detect_tool_in_dir "$dir")"
    [[ "$t" == "unknown" ]] && continue

    # Prefer shallower dirs, then dirs with wrapper/settings, then common backend names.
    prio=50
    if [[ -f "$dir/gradlew" || -f "$dir/mvnw" || -f "$dir/settings.gradle.kts" || -f "$dir/settings.gradle" ]]; then
      prio=$((prio - 20))
    fi
    case "$(basename "$dir")" in
      backend|server|api|service|jvm) prio=$((prio - 10)) ;;
    esac
    score=$(( depth * 100 + prio ))
    if [[ "$score" -lt "$best_score" || ( "$score" -eq "$best_score" && "$rel" < "${best_dir#"$root"/}" ) ]]; then
      best_score="$score"
      best_dir="$dir"
      best_tool="$t"
    fi
  done < <(
    find "$root" \
      \( -name .git -o -name node_modules -o -name build -o -name target -o -name .gradle -o -name .idea -o -name dist -o -name out -o -name .worktrees -o -name .scratch \) -prune \
      -o -maxdepth 4 -type f \( -name pom.xml -o -name build.gradle.kts -o -name build.gradle -o -name mvnw -o -name gradlew \) -print 2>/dev/null | LC_ALL=C sort
  )

  if [[ "$best_tool" != "unknown" && -n "$best_dir" ]]; then
    build_dir="$best_dir"
    rel_build_dir="${best_dir#"$root"/}"
  fi
  tool="$best_tool"
}

detect_languages() {
  local has_java=0 has_kotlin=0
  if [[ -d "$build_dir/src/main/kotlin" || -d "$build_dir/src/test/kotlin" ]]; then
    has_kotlin=1
  elif find "$build_dir" -maxdepth 4 \( -path '*/src/main/kotlin' -o -path '*/src/test/kotlin' \) -type d -print -quit 2>/dev/null | grep -q .; then
    has_kotlin=1
  elif [[ -d "$build_dir/src" ]] && find "$build_dir/src" -maxdepth 6 -name '*.kt' -print -quit 2>/dev/null | grep -q .; then
    has_kotlin=1
  elif [[ -f "$build_dir/pom.xml" ]] && grep -qE 'kotlin-maven-plugin|kotlin-stdlib' "$build_dir/pom.xml" 2>/dev/null; then
    has_kotlin=1
  elif [[ -f "$build_dir/build.gradle.kts" || -f "$build_dir/build.gradle" ]] && grep -qE 'org\.jetbrains\.kotlin|kotlin\("jvm"\)' "$build_dir"/build.gradle* 2>/dev/null; then
    has_kotlin=1
  fi

  if [[ -d "$build_dir/src/main/java" || -d "$build_dir/src/test/java" ]]; then
    has_java=1
  elif find "$build_dir" -maxdepth 4 \( -path '*/src/main/java' -o -path '*/src/test/java' \) -type d -print -quit 2>/dev/null | grep -q .; then
    has_java=1
  elif [[ -d "$build_dir/src" ]] && find "$build_dir/src" -maxdepth 6 -name '*.java' -print -quit 2>/dev/null | grep -q .; then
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
  local pom="$build_dir/pom.xml"
  local gradle_file=""
  [[ -f "$build_dir/build.gradle.kts" ]] && gradle_file="$build_dir/build.gradle.kts"
  [[ -z "$gradle_file" && -f "$build_dir/build.gradle" ]] && gradle_file="$build_dir/build.gradle"
  local catalog="$build_dir/gradle/libs.versions.toml"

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

  if [[ -z "$java_ver" && -f "$build_dir/.java-version" ]]; then
    java_ver=$(awk 'NR==1 { gsub(/[[:space:]]/, ""); print }' "$build_dir/.java-version")
  elif [[ -z "$java_ver" && -f "$root/.java-version" ]]; then
    java_ver=$(awk 'NR==1 { gsub(/[[:space:]]/, ""); print }' "$root/.java-version")
  elif [[ -z "$java_ver" && -f "$build_dir/.sdkmanrc" ]]; then
    java_ver=$(sed -nE 's/^java=([0-9]+(\.[0-9]+)*).*/\1/p' "$build_dir/.sdkmanrc" | awk 'NR==1 { print }')
  elif [[ -z "$java_ver" && -f "$root/.sdkmanrc" ]]; then
    java_ver=$(sed -nE 's/^java=([0-9]+(\.[0-9]+)*).*/\1/p' "$root/.sdkmanrc" | awk 'NR==1 { print }')
  fi

  if [[ -z "$boot_ver" ]] && command -v python3 >/dev/null 2>&1 && [[ -f "$SCRIPT_DIR/glow_boot.py" ]]; then
    boot_ver="$(python3 -c 'import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import glow_boot; print(glow_boot.detect_spring_boot_version(Path(sys.argv[2])) or "")' "$SCRIPT_DIR" "$build_dir" 2>/dev/null || true)"
  fi

  [[ -n "$java_ver" ]] && echo "JAVA_VERSION=$java_ver"
  [[ -n "$kotlin_ver" ]] && echo "KOTLIN_VERSION=$kotlin_ver"
  [[ -n "$boot_ver" ]] && echo "SPRING_BOOT_VERSION=$boot_ver"
  return 0
}

detect_spring_and_hints() {
  local build_files=()
  while IFS= read -r bf; do
    [[ -n "$bf" ]] && build_files+=("$bf")
  done < <(
    find "$build_dir" -maxdepth 3 \
      \( -name .git -o -name build -o -name target -o -name node_modules -o -name .gradle \) -prune \
      -o -type f \( -name pom.xml -o -name 'build.gradle*' -o -name 'settings.gradle*' -o -name '*.versions.toml' \) -print 2>/dev/null | LC_ALL=C sort
  )

  local spring_boot="no"
  local hints=()
  if [[ ${#build_files[@]} -gt 0 ]]; then
    if grep -qE 'org\.springframework\.boot|spring-boot-starter' "${build_files[@]}" 2>/dev/null; then
      spring_boot="yes"
    fi
    grep -qE 'spring-kafka|kafka-clients|spring-cloud-stream-binder-kafka' "${build_files[@]}" 2>/dev/null && hints+=("kafka")
    grep -qE 'spring-boot-starter-data-jpa|hibernate-core|jakarta\.persistence' "${build_files[@]}" 2>/dev/null && hints+=("jpa")
    grep -qE 'flyway-core|org\.flywaydb' "${build_files[@]}" 2>/dev/null && hints+=("flyway")
    grep -qE 'liquibase-core|org\.liquibase' "${build_files[@]}" 2>/dev/null && hints+=("liquibase")
    grep -qE 'spring-boot-starter-security|spring-security|oauth2-resource-server' "${build_files[@]}" 2>/dev/null && hints+=("security")
    grep -qE 'resilience4j' "${build_files[@]}" 2>/dev/null && hints+=("resilience4j")
    grep -qE 'spring-modulith' "${build_files[@]}" 2>/dev/null && hints+=("modulith")
    grep -qE 'db-scheduler|kagkarlsson' "${build_files[@]}" 2>/dev/null && hints+=("db-scheduler")
    grep -qE 'testcontainers' "${build_files[@]}" 2>/dev/null && hints+=("testcontainers")
    grep -qE 'spring-boot-starter-webflux|reactor-core' "${build_files[@]}" 2>/dev/null && hints+=("webflux")
  fi

  echo "SPRING_BOOT=$spring_boot"
  if [[ ${#hints[@]} -gt 0 ]]; then
    local joined
    joined="$(IFS=,; echo "${hints[*]}")"
    echo "STACK_HINTS=$joined"
  else
    echo "STACK_HINTS=none"
  fi
}

emit_auto_commands() {
  local cmd
  case "$tool" in
    maven)
      if [[ -n "$rel_build_dir" ]]; then
        if [[ -x "$build_dir/mvnw" || -f "$build_dir/mvnw" ]]; then
          cmd="./$rel_build_dir/mvnw -f $rel_build_dir/pom.xml"
        else
          cmd="mvn -f $rel_build_dir/pom.xml"
        fi
      else
        cmd="mvn"
        [[ -x "$root/mvnw" || -f "$root/mvnw" ]] && cmd="./mvnw"
      fi
      echo "  # Targeted test: $cmd test -Dtest=<TestClass>"
      echo "  # Unit tests:    $cmd test"
      echo "  # Full verify:   $cmd verify"
      ;;
    gradle)
      if [[ -n "$rel_build_dir" ]]; then
        if [[ -x "$build_dir/gradlew" || -f "$build_dir/gradlew" ]]; then
          cmd="./$rel_build_dir/gradlew -p $rel_build_dir"
        else
          cmd="gradle -p $rel_build_dir"
        fi
      else
        cmd="gradle"
        [[ -x "$root/gradlew" || -f "$root/gradlew" ]] && cmd="./gradlew"
      fi
      echo "  # Targeted test: $cmd test --tests \"*<TestClass>*\""
      echo "  # Unit tests:    $cmd test"
      echo "  # Full check:    $cmd check"
      ;;
  esac
}

tool=""
discover_build_root
langs="$(detect_languages)"

if [[ "$SUMMARY" -eq 1 ]]; then
  if [[ "$tool" == "unknown" ]]; then
    echo "BUILD_TOOL=none"
    echo "SPRING_BOOT=no"
    echo "LANGUAGES=$langs"
    echo "STACK_HINTS=none"
    exit 0
  fi
  echo "BUILD_TOOL=$tool"
  [[ -n "$rel_build_dir" ]] && echo "BUILD_DIR=$rel_build_dir"
  echo "LANGUAGES=$langs"
  detect_versions
  detect_spring_and_hints
  exit 0
fi

for doc in AGENTS.md CLAUDE.md; do
  f="$root/$doc"
  [[ -f "$f" ]] || continue
  out=$(awk -v doc="$doc" '
    /^[[:space:]]*(```|~~~)/ { fence=!fence; next }
    !fence && /^#+ / { heading=$0 }
    /(^|[`[:space:]])((\.\/)?([A-Za-z0-9._-]+\/)*(mvnw?|gradlew?)|(\.\/)?scripts\/verify\.sh)([[:space:]`]|$)/ {
      if (heading != last) { print doc ": " heading; last = heading }
      print "  " $0
      n++
    }
    END { exit n == 0 }' "$f") || continue
  echo "BUILD_TOOL=$tool"
  [[ -n "$rel_build_dir" ]] && echo "BUILD_DIR=$rel_build_dir"
  echo "LANGUAGES=$langs"
  detect_versions
  detect_spring_and_hints
  echo "SOURCE=$doc"
  echo "$out"
  if [[ "$tool" != "unknown" ]] && ! printf '%s\n' "$out" | grep -qE '(mvnw?|gradlew?)[[:space:]][^`]*\b(test|verify|check)\b'; then
    emit_auto_commands
  fi
  exit 0
done

case "$tool" in
  maven|gradle)
    echo "BUILD_TOOL=$tool"
    [[ -n "$rel_build_dir" ]] && echo "BUILD_DIR=$rel_build_dir"
    echo "LANGUAGES=$langs"
    detect_versions
    detect_spring_and_hints
    echo "SOURCE=auto-detected"
    emit_auto_commands
    exit 0
    ;;
  *)
    echo "BLOCKED: no build commands documented in $root/AGENTS.md or CLAUDE.md, and no pom.xml or build.gradle(.kts) found." >&2
    exit 3
    ;;
esac
