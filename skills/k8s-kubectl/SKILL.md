---
name: k8s-kubectl
description: Read-only Kubernetes workload inspection and diagnostics with raw kubectl. Use when verifying a deploy, reading pod logs, checking pod env var names or ExternalSecrets, probing Spring Boot actuator health, or diagnosing ImagePullBackOff, CrashLoopBackOff, OOMKilled, not-ready pods, ingress errors, or Cilium network policy timeouts. Not for Argo CD sync, duplicate apps, or app definitions (argocd-inspect).
compatibility: Requires kubectl and jq.
---

# Kubernetes kubectl inspection

Read-only inspection of a service on any Kubernetes cluster using standard `kubectl` contexts. Every step has a helper script in `scripts/` (run by absolute path from this skill's folder); fall back to raw `kubectl` for anything no script covers.

## Context selection

Switch to the target cluster using standard kubeconfig contexts before running scripts:

```bash
kubectl config get-contexts
kubectl config use-context <context-name>
```

Confirm `kubectl config current-context` matches the intended environment (non-prod vs prod) before inspecting or acting.

Every script also honors `K8S_CTX=<context>`: `K8S_CTX=<context> scripts/app-status.sh ...`. Pin `K8S_CTX` whenever one task reads multiple clusters (e.g., staging then prod) or another session may switch the global context meanwhile.

## Verify a deploy

1. **Context**: `kubectl config current-context` (switch with `kubectl config use-context <context>` if needed). Done when the target cluster context is active.
2. **Status**: `scripts/app-status.sh <namespace> <name-substring>`. Done when you know, per pod: image, ready, restarts, waiting reason, last exit, and per service: ready endpoints.
   - The substring matches Kubernetes object names (from Helm `metadata.name`), which can differ from the GitHub repository name (for example, after a repo rename). Search by the shortest distinctive word.
   - Warning events linger about an hour. Compare each event's `last=` timestamp with pod start times before blaming current pods.
3. **Logs**: `scripts/app-logs.sh <namespace> <name-substring> [regex] [--previous] [--since=10m]`. Flattens structured JSON log lines to `LEVEL logger message` plus stack traces (passes plain text through). Use `--previous` for a crashed container and `--since` to see whether a failure is still happening. Done when startup is accounted for (`Started ...` reached, or the first `ERROR` found; for a Kafka consumer, also `partitions assigned` or the first consumer `WARN`/`ERROR`).
4. **Config**: `scripts/app-config.sh <namespace> <name-substring>`. Lists env var **names** (never values) and any ExternalSecrets with their sync state. Done when expected variables are present and every ExternalSecret is `SecretSynced`.
5. **Health**: `scripts/health-check.sh <namespace> <deployment> [api-path] [mgmt-port] [app-port]` (pass a StatefulSet as `statefulset/<name>`). Port-forwards using ephemeral local ports and probes `/actuator/health`, liveness, readiness (default port 8081, or pass 8080 if management shares the app port; set `HEALTH_BASE_PATH=/manage` if the service overrides `management.endpoints.web.base-path`), and one API path (default port 8080). A secured API answering `401` without a token is healthy. Done when readiness returns `200`.

Report the evidence (script output lines), not just a summary.

## Diagnose

- **ImagePullBackOff**: Verify the image tag exists in your container registry. A `401 ... anonymous token` from kubelet often means the tag is missing (kubelet falls back to anonymous retry). After a repo rename, check that the Helm `image:` repository matches what CI pushes.
- **CrashLoopBackOff**: Check `last-exit` in `app-status.sh`.
  - `OOMKilled/137`: memory limit (`mem=` next to it) is too low; compare with `kubectl -n <ns> top pods`.
  - `Error/1`: the application exited; inspect `app-logs.sh ... --previous`.
  - `Error/143`: `SIGTERM` — usually a failed liveness probe (check `Unhealthy` events) or a node drain, not an app crash.
- **Pending pod**: `FailedScheduling` in warning events names the missing resource (CPU, memory, node affinity, taint).
- **Ingress 404/502/503, or `endpoints ready=0/N`**: Zero ready endpoints means no pod passes readiness (run `health-check.sh`) or the Service selector does not match pod labels.
- **Timeouts to another service, database, or external host** (Cilium clusters): Run `scripts/app-netpol.sh <namespace> <name-substring> [host...]`. Done when its `Egress verdict` and each `host` line are read. `egress DEFAULT-DENY` silently drops every peer missing from the policy. For an ingress rule, the caller's own policy also needs the matching egress rule. Distroless containers have no shell to probe from, so the policy verdict and log timestamps are the evidence.
- **Kafka consumer never starts**: Filter logs with `app-logs.sh <ns> <app> 'Consumer|Kafka|authoriz|partitions'`.
  - Repeated `Bootstrap broker ... disconnected` with no auth error: packets are dropped (missing network policy egress or firewall rule).
  - `Topic authorization failed` followed by `Fatal consumer exception; stopping container`: network is fine, credentials/ACL lack read access on the topic or consumer group.
- **Several ReplicaSets or images flip-flopping**: Two Argo CD Applications may claim the same Deployment. Switch to `argocd-inspect` and run `argo-conflicts.sh`.
- **`TLS handshake timeout` from kubectl**: Transient API-server hiccup; re-run once.

## Guardrails

Print only **names** of env vars and secrets: `app-config.sh` strips values on purpose, and kubeconfig holds credentials so leave it unread. Even if RBAC allows reading Secrets, never run `kubectl get secret -o yaml|json|jsonpath`, never base64-decode secret data, and never run `exec ... env`; `kubectl describe secret` (key names and byte sizes only) is the maximum. Run `scripts/k8s-access.sh <namespace>` to check what your current identity can do. Any write action (`apply`, `delete pod`, `rollout restart`, `scale`, debug pods) requires explicit user approval first.
