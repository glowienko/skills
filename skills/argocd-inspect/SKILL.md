---
name: argocd-inspect
description: Renders, diffs, conflict-checks, and manually syncs Argo CD Applications directly via kubectl without Argo CLI login. Use when a deploy is OutOfSync or Degraded, or two Argo apps fight over one Deployment. Not for pod logs or Cilium diagnostics (k8s-kubectl).
compatibility: Requires kubectl, helm, jq, and yq (Go v4).
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/scripts/*" *)
---

# Argo CD Inspection and Manual Sync

Reads Argo CD `Application` CRDs directly from the `argocd` namespace of the active `kubectl` context (pin with `K8S_CTX=<context>`). Script paths below are relative to this skill's directory.

## Diagnose an app

1. **List:** `scripts/argo-apps.sh <substring>` (matches app name, repo URL, or destination namespace). Done when sync status, health, revision/chart, ApplicationSet owner, finalizers, `syncPolicy`, last operation message, `conditions`, and `drift` are known:
   - `SharedResourceWarning`: another app claims the same object → go to step 2.
   - `ComparisonError`: missing repo/revision or Helm render failure.
   - `InvalidSpecError`: destination namespace blocked by `AppProject`.
   - `SyncError`: inspect `lastOp` and `drift` objects.
   - `RepeatedResourceWarning`: duplicate rendered manifests (often colliding ExternalSecret names).
2. **Conflicts:** `scripts/argo-conflicts.sh <namespace>`. Done when shared objects and every claiming Application are listed (or none found).

## Force a manual sync

When Argo will not retry a failed revision (`automated` without `selfHeal`) and `applications.argoproj.io` patch RBAC is read-only:

1. **Prefer git** (a new commit triggers normal auto-sync) or an Argo UI normal sync with prune when available.
2. **Render & diff (read-only):** `scripts/argo-manual-sync.sh <app>`. Renders multi-source Helm inputs with Argo's tracking metadata, checks every referenced Secret/ConfigMap/ServiceAccount, and runs `kubectl diff`. Done when `rendered` matches `owned`, zero references are `MISSING`, and every diff hunk is understood.
3. **Apply (explicit user approval required):** show the diff summary and obtain explicit user approval (respecting workspace rules requiring the user to execute prod writes directly), then run `scripts/argo-manual-sync.sh <app> --apply --yes`. Done when every Deployment rolls out cleanly and `argo-apps.sh <app>` shows `Synced`/`Healthy` with `drift=none`.

Leave `prune candidate` objects untouched unless the user explicitly approves deleting them.

## Repo rename: orphaned-app pattern

After a repository rename, GitHub redirects keep an old Argo CD Application rendering the same workloads alongside the new one (`automated.prune: true` causes flip-flopping ReplicaSets or `ImagePullBackOff`). Remove the old Application manifest via GitOps PR after confirming `finalizers=none` (or use **Non-cascading** delete in the UI temporarily).

## Sync gotchas

- `automated` without `selfHeal` stays quiet on an already-synced revision until manually synced.
- Avoid **Replace** sync and explicit Helm `null` overrides (e.g. `resources.limits.cpu: null`, which can render as `0`); prefer normal sync with prune.
