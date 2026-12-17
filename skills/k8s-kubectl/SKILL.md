---
name: k8s-kubectl
description: Runs read-only kubectl diagnostics and Ingress, Cilium network-policy, and Spring Security exposure reviews on Kubernetes workloads. Use when checking deploys, inspecting pod logs, diagnosing CrashLoopBackOff or Cilium egress drops, or reviewing service exposure. Not for Argo CD sync/drift (argocd-inspect).
compatibility: Requires kubectl and jq.
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/scripts/*" *)
---

# Kubernetes kubectl Inspection

Read-only inspection via standard `kubectl` contexts. Script paths below are relative to this skill's directory; use raw read-only `kubectl` where no helper applies.

## Context selection

Confirm `kubectl config current-context` before running scripts (or pin `K8S_CTX=<context>` when reading several clusters).

## Verify a deploy

1. **Status:** `scripts/app-status.sh <namespace> <name-substring>`. Done when image, ready count, restarts, waiting reason, last exit, and Service endpoints are known. Compare event `last=` timestamps against pod start times before blaming current pods.
2. **Logs:** `scripts/app-logs.sh <namespace> <name-substring> [regex] [--previous] [--since=10m]`. Flattens JSON logs to `LEVEL logger message` and preserves stack traces. Done when startup (`Started ...` or first `ERROR`, plus `partitions assigned` for Kafka consumers) is verified.
3. **Config:** `scripts/app-config.sh <namespace> <name-substring>`. Lists env var **names** (never values) and ExternalSecret sync states. Done when expected vars exist and ExternalSecrets report `SecretSynced`.
4. **Health:** `scripts/health-check.sh <namespace> <deployment> [api-path] [mgmt-port] [app-port]` (`statefulset/<name>` for StatefulSets; `HEALTH_BASE_PATH=/manage` when overridden). Port-forwards ephemeral ports and probes `/actuator/health`, liveness, readiness (default 8081), and one API path (default 8080; `401` on a secured API is healthy). Done when readiness returns `200`.

Quote verbatim script output lines as evidence.

## Diagnose

- **ImagePullBackOff:** verify the image tag exists and the Helm `image:` repo matches CI output.
- **CrashLoopBackOff:** inspect `last-exit` (`OOMKilled/137` → compare `kubectl -n <ns> top pods` vs memory limit; `Error/1` → `app-logs.sh ... --previous`; `Error/143` → `SIGTERM` from failed liveness probe or node drain).
- **Pending pod:** `FailedScheduling` names the missing CPU/memory/affinity/taint constraint.
- **Ingress 404/502/503 or `endpoints ready=0/N`:** run `health-check.sh` and check Service selectors against pod labels.
- **Cilium egress/ingress timeouts:** `scripts/app-netpol.sh <namespace> <name-substring> [host...]`; read `Egress verdict` and each `host` line.
- **Kafka consumer stuck:** `app-logs.sh <ns> <app> 'Consumer|Kafka|authoriz|partitions'` (`Bootstrap broker ... disconnected` → egress/firewall drop; `Topic authorization failed` → missing ACL/credentials).
- **Flip-flopping ReplicaSets/images:** check `argocd-inspect` (`argo-conflicts.sh`).
- **`TLS handshake timeout`:** transient API-server hiccup; rerun once.

## Exposure review pitfalls

Inspect app mappings, Spring Security config, Helm values/templates, and live cluster state; cite file and cluster evidence:
- Set `ingress.enabled: false` explicitly when removing an Ingress (base values can keep it `true`).
- `kubectl port-forward` hits loopback and bypasses `CiliumNetworkPolicy`; rely on `pods/portforward` RBAC plus app auth/scopes.
- Search for in-cluster and scheduled callers before moving an endpoint to a loopback-only connector.

## Guardrails

Print only **names** of env vars and secrets; leave kubeconfig unread. Never run `kubectl get secret -o yaml|json|jsonpath` or base64-decode secret data (`kubectl describe secret` key names/sizes is the maximum).
Never run `exec ... env` in a pod (only `scripts/app-config.sh` lists env var names). Use `scripts/k8s-access.sh <namespace>` to inspect RBAC. Obtain explicit user approval (and honor workspace production-write rules) before any mutating command (`apply`, `delete`, `rollout restart`, `scale`, `kubectl debug`).
