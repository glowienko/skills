---
name: service-exposure-review
description: Code-first review of Kubernetes ingress, network policy, and Spring Security endpoint exposure. Use when a ticket or PR proposes removing an ingress, adding a loopback/admin port, restricting endpoints to port-forward only, or asking whether extra security config is needed. Not for runtime pod or log debugging (k8s-kubectl).
compatibility: Optional kubectl for read-only live cluster verification.
---

# Service exposure review

Give a direct verdict backed by evidence from application code, Helm values, chart templates, and live cluster state (read-only). Avoid over-engineered security (e.g., extra loopback Tomcat connectors) when simpler layers already enforce the boundary.

## Procedure

1. **Inventory endpoints.** Search application source (`src/main` or monorepo `*/src/main`) for security and HTTP mappings:
   ```bash
   grep -rIn --include='*.kt' --include='*.java' --exclude-dir={.git,target,build,test} -E "PreAuthorize|SecurityFilterChain|@(Get|Post|Put|Delete|Patch)Mapping|RequestMapping|addAdditionalTomcatConnectors" .
   ```
   Record each endpoint's path, HTTP method, and required authority/scope. Done when every HTTP mapping is cataloged.
2. **Find callers.** Before labelling any endpoint "admin", search the workspace for the service name and endpoint path (excluding `.git`, `target`, `build`):
   ```bash
   grep -rIn --exclude-dir={.git,target,build} -E "<svc-name>|<endpoint-path>" .
   ```
   An endpoint called by another service's scheduled job or batch worker is an integration endpoint, not an operator-only admin endpoint — binding it to loopback breaks that caller. Done when in-cluster and scheduled callers are confirmed or ruled out.
3. **Inspect Helm values & chart templates.** Check `helm/values.yml` and per-environment values files for:
   - `ingress.enabled` / `ingress.hosts` (note: commenting out `hosts` alone may leave `ingress.enabled: true` from base values — always set `ingress.enabled: false` explicitly)
   - Network policies (`NetworkPolicy` or `CiliumNetworkPolicy` ingress rules restricting which pods may reach the app port)
   - Management/actuator port (`management.server.port`)
   - Swagger/OpenAPI annotations or URLs pointing at public hosts
4. **Inspect Spring Security configuration.** Check `SecurityFilterChain` beans, `@EnableMethodSecurity`, catch-all rules (`anyRequest().authenticated()`), Swagger/OpenAPI paths, and actuator exposure (`management.endpoints.web.exposure.include`).
5. **Evaluate defense-in-depth layers.** A caller needs all four to succeed:
   - Network path (Ingress, or a pod allowed by NetworkPolicy/CNP)
   - Valid auth token / credentials
   - Required scope / role (`@PreAuthorize`)
   - Kubernetes RBAC (`pods/portforward`) when using port-forward

   Removing the Ingress is often the entire fix. A dedicated loopback connector is justified only for truly operator-only endpoints that have no in-cluster callers and cannot be gated by scope + network policy.
6. **Verify live state (read-only, when cluster access is available).**
   ```bash
   kubectl -n <ns> get ingress
   kubectl -n <ns> get networkpolicy,ciliumnetworkpolicy -o json
   ```
7. **List cleanup items** accompanying ingress removal: stale Swagger/OpenAPI annotations, README environment links, and runbook links.

## Pitfalls

- **Port-forward bypasses NetworkPolicy/CNP.** `kubectl port-forward` reaches the pod over loopback, so Kubernetes `pods/portforward` RBAC plus app-level auth/scopes gate it rather than network policies.
- **Public Swagger/OpenAPI.** If Swagger paths are `permitAll`, removing the ingress also stops exposing API docs externally.
- **Dead `spring.security.user` config.** Flag hardcoded default user properties as likely unused when a custom `SecurityFilterChain` or JWT resource server is configured.

## Output shape

1. Verdict first: is extra security config needed (yes/no)?
2. Evidence bullets with exact file paths.
3. Concrete change list.
4. Side findings, marked as verified or unverified.
5. Anything that could not be checked.
