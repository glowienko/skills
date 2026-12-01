---
name: argocd-inspect
description: Inspect, detect resource conflicts, and manually render/diff/sync Argo CD Applications via kubectl. Use when a deploy is OutOfSync, Degraded, or failing to sync, when an app needs a sync Argo will not start, or when two apps fight over the same Deployment (often after a repo rename). Not for pod logs, health, or workload inspection (k8s-kubectl).
compatibility: Requires kubectl, helm, jq, and yq (Go v4).
---

# Argo CD inspection and manual sync

Reads Argo CD `Application` CRDs directly from the `argocd` namespace of the active `kubectl` context — no Argo CD CLI or UI login required. Switch to the target cluster first (`kubectl config use-context <context>`), or pin a single invocation without mutating the global context via `K8S_CTX=<context> scripts/argo-apps.sh ...`.

Useful in environments where developers have read-only RBAC on `applications.argoproj.io` (so `argocd app sync` / `kubectl patch app` are denied) while workload namespaces remain writable. Use the `k8s-kubectl` skill to check namespace RBAC permissions.

## Diagnose an app

1. **List**: `scripts/argo-apps.sh <substring>` (matches app name, repo URL, or destination namespace). Done when you have, per app: sync status, health, revision and chart, owning ApplicationSet, finalizers, `syncPolicy`, the last operation message (where the real sync error lives), `conditions`, and `drift` (objects OutOfSync or not Healthy).
   - `SharedResourceWarning`: another app claims the same object, and the message names both apps. Go to step 2.
   - `ComparisonError`: Argo cannot build the target state, so nothing syncs. The message explains why: `repository not found` (source repo deleted or inaccessible), a missing revision, or a Helm render error.
   - `InvalidSpecError`: the destination namespace is not allowed by the app's `AppProject`.
   - `SyncError`: the last sync failed; `lastOp` and the `drift` objects show which part failed.
   - `RepeatedResourceWarning`: the rendered manifests contain the same object multiple times (often colliding ExternalSecret names), so only one copy wins.
2. **Conflicts**: `scripts/argo-conflicts.sh <namespace>`. Done when it prints either no shared objects or the exact objects and every Application claiming them.

## Force a manual sync

When Argo is stuck on a revision (for example, `lastOp=Failed ... retried 5 times`, the underlying cause like a missing secret is now fixed, and `automated` without `selfHeal` will not retry the same revision):

1. **Prefer git when possible.** A new commit + redeploy gives Argo a new revision and triggers normal auto-sync. Otherwise the user can sync in the Argo UI (normal sync with prune, not Replace), or you can sync manually below.
2. **Render and diff (read-only)**: `scripts/argo-manual-sync.sh <app>`.
   - Renders the app's exact multi-source Helm inputs (git `ref: values` revision, value files in Argo's order, OCI chart version, live cluster API versions).
   - Preserves Argo's tracking metadata (`argocd.argoproj.io/tracking-id` annotation or `app.kubernetes.io/instance` label) so Argo keeps ownership.
   - Verifies every Secret, ConfigMap, key, and ServiceAccount referenced by rendered Deployments.
   - Runs `kubectl diff` against the live cluster.
   - Done when `rendered` matches `owned`, zero references are `MISSING`, and you can explain each diff hunk.
3. **Apply (with user approval)**: Show the diff summary and get explicit go-ahead, then run `scripts/argo-manual-sync.sh <app> --apply`. Done when every Deployment reports `successfully rolled out` and `argo-apps.sh <app>` shows `Synced`/`Healthy` with `drift=none`.

`prune candidate` lines are objects the app owns that the render no longer contains; the script leaves them in place — delete them only with the user's approval.

## Repo rename: the orphaned-app pattern

When a repository is renamed, GitOps pipelines often generate a new Argo CD Application while leaving the old definition file behind. Because GitHub redirects the old repo URL, both apps continue rendering and syncing the same Kubernetes objects with `automated.prune: true` — whichever syncs last wins (causing `ImagePullBackOff` on stale images, flip-flopping ReplicaSets, or vanishing Deployments).

Fix it by removing the old Application definition file in your GitOps repo via PR. Confirm `finalizers=none` first so removing the stale Application leaves the live workloads intact for the successor app. Deleting only in the Argo UI is temporary if an ApplicationSet regenerates it; if a manual UI delete is needed temporarily, pick **Non-cascading**.

## Sync gotchas

- `automated` without `selfHeal` does not retry a revision it already synced, so an orphaned app pinned to an old commit stays quiet until someone syncs it by hand.
- **Replace** sync deletes and recreates objects. Explicit Helm `null` values (such as `resources.limits.cpu: null`) can render as `0` and fail validation. Prefer normal sync with prune and omit explicit `null` overrides in Helm values.
