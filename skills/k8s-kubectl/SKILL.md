---
name: k8s-kubectl
description: Read-only kubectl diagnostics and Ingress/network-policy/Spring Security exposure review. Use for deploy checks, logs, CrashLoopBackOff, Cilium. Not for Argo CD (argocd-inspect).
compatibility: Requires kubectl and jq.
---

# Kubernetes kubectl inspection

Read-only inspection via standard `kubectl` contexts. Helpers in `scripts/` run from this skill's folder; use raw `kubectl` where none covers it.

## Context selection

Confirm `kubectl config current-context` before running scripts (switch with `get-contexts` / `use-context <name>`). Scripts also honor `K8S_CTX=<context>`; pin it when reading several clusters or another session may switch context.

## Verify a deploy

1. **Status**: `scripts/app-status.sh <namespace> <name-substring>`. Done when you know, per pod: image, ready, restarts, waiting reason, last exit; per service: ready endpoints. The substring matches Kubernetes object names (Helm `metadata.name`), which can differ from the repo name after a rename; use the shortest distinctive word. Warning events linger about an hour—compare `last=` with pod start times before blaming current pods.
2. **Logs**: `scripts/app-logs.sh <namespace> <name-substring> [regex] [--previous] [--since=10m]`. Flattens JSON log lines to `LEVEL logger message` and keeps stack traces; `--previous` for a crashed container, `--since` to see whether a failure is ongoing. Done when startup is accounted for (`Started ...` or the first `ERROR`; for a Kafka consumer also `partitions assigned` or its first `WARN`/`ERROR`).
3. **Config**: `scripts/app-config.sh <namespace> <name-substring>`. Lists env var **names** (never values) and ExternalSecrets with sync state. Done when expected variables are present and every ExternalSecret is `SecretSynced`.
4. **Health**: `scripts/health-check.sh <namespace> <deployment> [api-path] [mgmt-port] [app-port]` (StatefulSet as `statefulset/<name>`). Port-forwards ephemeral local ports and probes `/actuator/health`, liveness, readiness (default 8081; pass 8080 when management shares the app port; `HEALTH_BASE_PATH=/manage` when `management.endpoints.web.base-path` is overridden) plus one API path (default 8080). A secured API answering `401` without a token is healthy. Done when readiness returns `200`.

Report script output lines as evidence, not just a summary.

## Diagnose

- **ImagePullBackOff**: verify the image tag exists; a kubelet `401 ... anonymous token` often means it is missing. After a repo rename, check the Helm `image:` repository matches what CI pushes.
- **CrashLoopBackOff**: check `last-exit` in `app-status.sh`. `OOMKilled/137` → memory limit (`mem=`) too low, compare `kubectl -n <ns> top pods`; `Error/1` → app exited, read `app-logs.sh ... --previous`; `Error/143` → `SIGTERM`, usually a failed liveness probe (`Unhealthy` events) or node drain.
- **Pending pod**: `FailedScheduling` names the missing resource (CPU, memory, node affinity, taint).
- **Ingress 404/502/503 or `endpoints ready=0/N`**: no pod passes readiness (run `health-check.sh`) or the Service selector misses pod labels.
- **Timeouts to another service, database, or external host** (Cilium): `scripts/app-netpol.sh <namespace> <name-substring> [host...]`; read its `Egress verdict` and each `host` line. `egress DEFAULT-DENY` drops every peer missing from the policy, and an ingress rule also needs the caller's matching egress rule. Distroless containers have no shell to probe from, so the policy verdict plus log timestamps are the evidence.
- **Kafka consumer never starts**: filter logs with `app-logs.sh <ns> <app> 'Consumer|Kafka|authoriz|partitions'`. Repeated `Bootstrap broker ... disconnected` with no auth error means packets are dropped (missing egress or firewall rule); `Topic authorization failed` with `Fatal consumer exception` means credentials/ACL lack read on the topic or group.
- **Several ReplicaSets or images flip-flopping**: two Argo CD Applications may claim one Deployment; switch to `argocd-inspect` and run `argo-conflicts.sh`.
- **`TLS handshake timeout` from kubectl**: transient API-server hiccup; re-run once.

## Exposure review pitfalls

Check app mappings and Spring Security config, Helm values/templates, then read-only cluster state; done when verdict cites file/cluster evidence.

- **Ingress removal**: base values can keep `ingress.enabled: true` after you comment out `hosts`; set it `false` explicitly.
- **Port-forward bypass**: `kubectl port-forward` hits loopback, bypassing `CiliumNetworkPolicy`; only `pods/portforward` RBAC plus app auth/scopes gate it.
- **Admin or integration**: before moving an endpoint to a loopback-only connector, search for in-cluster and scheduled callers; another service's job on that path makes it an integration endpoint.
- Removing the Ingress is usually the whole fix; add a connector only when no caller exists and scope plus policy cannot gate the endpoint.

## Guardrails

Print only **names** of env vars and secrets: `app-config.sh` strips values on purpose, and kubeconfig holds credentials so leave it unread. Even with Secret read RBAC, never run `kubectl get secret -o yaml|json|jsonpath`, never base64-decode secret data, and never run `exec ... env`; `kubectl describe secret` (key names and byte sizes) is the maximum. `scripts/k8s-access.sh <namespace>` shows what your identity can do. Any write (`apply`, `delete pod`, `rollout restart`, `scale`, debug pods) needs explicit user approval first.
