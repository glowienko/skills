#!/usr/bin/env bash
# verify-drift.sh: Detect drift in covered files since a recorded formal-verification sync SHA.
#
# Usage:
#   verify-drift.sh --skill PATH [--repo DIR]
#   verify-drift.sh --since SHA --file PATH [--file PATH ...] [--repo DIR]
#
# Reads `sync_sha: <sha>` and `covered_files:` (YAML list or `## Covered files` markdown list)
# from --skill PATH, then checks `git diff --name-only <sha> -- <covered_files>`.
#
# Exit codes:
#   0  DRIFT: NONE
#   1  DRIFT: DETECTED (one or more covered files changed or deleted since sync_sha)
#   2  ERROR (invalid args, missing sync_sha/covered_files, or invalid git ref)
set -euo pipefail

usage() {
  cat <<'EOF'
Usage:
  verify-drift.sh --skill PATH [--repo DIR]
  verify-drift.sh --since SHA --file PATH [--file PATH ...] [--repo DIR]

Checks whether any covered file changed (committed or uncommitted) since sync_sha.
Exits 0 on no drift, 1 on drift detected, 2 on usage/config/git error.
EOF
}

SKILL_FILE=""
SYNC_SHA=""
REPO_DIR="."
FILES=()

require_val() {
  if [[ $# -lt 2 || -z "$2" ]]; then
    echo "ERROR: missing value for $1" >&2
    exit 2
  fi
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help)
      usage
      exit 0
      ;;
    --skill)
      require_val "$@"
      SKILL_FILE="$2"
      shift 2
      ;;
    --since)
      require_val "$@"
      SYNC_SHA="$2"
      shift 2
      ;;
    --file)
      require_val "$@"
      FILES+=("$2")
      shift 2
      ;;
    --repo)
      require_val "$@"
      REPO_DIR="$2"
      shift 2
      ;;
    *)
      echo "ERROR: unknown argument: $1" >&2
      exit 2
      ;;
  esac
done

if [[ -n "$SKILL_FILE" ]]; then
  if [[ ! -f "$SKILL_FILE" ]]; then
    echo "ERROR: skill file not found: $SKILL_FILE" >&2
    exit 2
  fi
  if [[ -z "$SYNC_SHA" ]]; then
    SYNC_SHA="$(awk '
      /^[[:space:]]*sync_sha:[[:space:]]*/ {
        sub(/^[[:space:]]*sync_sha:[[:space:]]*/, "")
        gsub(/["'\''` ]/, "")
        print
        exit
      }
    ' "$SKILL_FILE")"
  fi
  if [[ ${#FILES[@]} -eq 0 ]]; then
    while IFS= read -r f; do
      [[ -n "$f" ]] && FILES+=("$f")
    done < <(awk '
      /^[[:space:]]*covered_files:[[:space:]]*\[.*\]/ {
        line=$0
        sub(/^[^[]*\[/, "", line)
        sub(/\][[:space:]]*$/, "", line)
        n=split(line, items, ",")
        for (i=1; i<=n; i++) {
          item=items[i]
          gsub(/^[[:space:]"'\''`]+|[[:space:]"'\''`]+$/, "", item)
          if (item != "") print item
        }
        next
      }
      /^[[:space:]]*covered_files:[[:space:]]*$/ { in_list=1; next }
      /^##[[:space:]]+[Cc]overed [Ff]iles[[:space:]]*$/ { in_list=1; next }
      in_list && /^[[:space:]]*-[[:space:]]+/ {
        line=$0
        sub(/^[[:space:]]*-[[:space:]]+/, "", line)
        gsub(/^["'\''`]|["'\''`]$/, "", line)
        sub(/[[:space:]].*$/, "", line)
        gsub(/^["'\''`]|["'\''`]$/, "", line)
        if (line != "") print line
        next
      }
      in_list && /^[[:space:]]*$/ { next }
      in_list { in_list=0 }
    ' "$SKILL_FILE")
  fi
fi

if [[ -z "$SYNC_SHA" ]]; then
  echo "ERROR: missing sync_sha (pass --since SHA or declare sync_sha: in --skill)" >&2
  exit 2
fi

if [[ ${#FILES[@]} -eq 0 ]]; then
  echo "ERROR: no covered files specified (pass --file PATH or declare covered_files: in --skill)" >&2
  exit 2
fi

if ! git -C "$REPO_DIR" rev-parse --show-toplevel >/dev/null 2>&1; then
  echo "ERROR: not a git repository: $REPO_DIR" >&2
  exit 2
fi

if ! SHORT_SHA="$(git -C "$REPO_DIR" rev-parse --short --verify "${SYNC_SHA}^{commit}" 2>/dev/null)"; then
  echo "ERROR: invalid sync commit SHA: $SYNC_SHA" >&2
  exit 2
fi

DRIFTED=()
while IFS= read -r changed; do
  [[ -n "$changed" ]] && DRIFTED+=("$changed")
done < <(git -C "$REPO_DIR" diff --name-only "$SYNC_SHA" -- "${FILES[@]}" | sort -u)

# Also catch covered files missing from both index and working tree if they never existed at SYNC_SHA
for f in "${FILES[@]}"; do
  if [[ ! -e "$REPO_DIR/$f" ]]; then
    already=0
    for d in "${DRIFTED[@]+"${DRIFTED[@]}"}"; do
      if [[ "$d" == "$f" ]]; then
        already=1
        break
      fi
    done
    if [[ "$already" -eq 0 ]]; then
      DRIFTED+=("$f (missing)")
    fi
  fi
done

if [[ ${#DRIFTED[@]} -gt 0 ]]; then
  for d in "${DRIFTED[@]}"; do
    echo "DRIFT: $d"
  done
  echo "DRIFT: DETECTED (${#DRIFTED[@]}/${#FILES[@]} covered files changed since $SHORT_SHA)"
  exit 1
fi

echo "DRIFT: NONE (checked ${#FILES[@]} covered files since $SHORT_SHA)"
exit 0
