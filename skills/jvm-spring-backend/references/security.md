# Security Rules

Loaded when touching HTTP endpoints, Spring Security configuration, Actuator exposure, or request/response logging.

## Design Question (Ask Before Coding)

When introducing a new endpoint whose auth model is not already locked in an ADR or `AGENTS.md`, ask the user:
> "What is the auth model for this endpoint: an end-user OAuth2/JWT token (and which scopes/roles), or service-to-service client credentials?"

Record the answer via `agent-docs`.

## Rules

- **Deny by default (BLOCKER):** configure `authorizeHttpRequests` so every unmatched path requires authentication (`anyRequest().authenticated()` or `.denyAll()`). Every new endpoint must have an explicit authorization rule. `jvm-invariant-gate.py` rejects the obvious `anyRequest().permitAll()`/`anyExchange().permitAll()`, Kotlin `authorize(anyRequest, permitAll)`, and wildcard `requestMatchers("/**").permitAll()` patterns as rule `permit-all-default`.
- **401 and 403 proof tests (BLOCKER):** every new or changed protected endpoint must have an integration test proving `401 Unauthorized` without credentials and `403 Forbidden` with a valid token lacking the required scope/role (not only the `200` happy path).
- **OAuth2 JWT issuer AND audience validation (BLOCKER):** an OAuth2 resource server must validate both `iss` (issuer) and `aud` (audience) claims. Validating issuer alone accepts tokens minted for a completely different service in the same IdP.
- **Method security for domain checks:** use `@PreAuthorize` or an explicit domain authorization policy for resource-ownership/tenant checks rather than relying solely on coarse URL patterns.
- **Actuator hardening (BLOCKER):** bind Actuator to a dedicated management port (`management.server.port`) and expose only `health,info,metrics,prometheus` explicitly. Wildcards (`*`) and sensitive endpoints (`env`, `beans`, `heapdump`, `configprops`, `shutdown`, `mappings`, `threaddump`) in deployed config are rejected by `spring-props-gate.py`.
- **Zero secrets in config/git & zero PII/tokens in logs (BLOCKER):** inject secrets via environment variables or secret stores (enforced by `spring-props-gate.py` / `jvm-invariant-gate.py`). Strip `Authorization` headers, tokens, passwords, and PII from log statements and exception messages.

## Traps

- **Happy-path-only security tests:** `@WithMockUser` on a controller test proves the happy path works while leaving a misconfigured `permitAll()` or missing scope check completely untested. Always assert `401` and `403` through the real security filter chain.
- **Logging full request bodies or headers:** request-logging filters or `toString()` on DTOs frequently dump bearer tokens, emails, or SSNs into centralized logs.
- **Missing `aud` validator:** Spring Security's default `JwtDecoder` validates `iss`, `exp`, and `nbf`, **not** `aud`. Register a `DelegatingOAuth2TokenValidator` that enforces the expected audience.

## Example

```java
// Bad: only tests 200 with a mocked user — a broken permitAll() or missing scope rule passes CI.
@Test
@WithMockUser(authorities = "SCOPE_orders:write")
void createsOrder() { /* asserts 201 only */ }

// Good: proves real security filter chain rejects unauthenticated (401) and wrong-scope (403) callers.
@Test
void rejectsUnauthenticatedAndWrongScope() {
    restClient.post().uri("/orders").exchange().expectStatus().isUnauthorized();
    restClient.post().uri("/orders")
        .headers(h -> h.setBearerAuth(tokenWithScope("orders:read")))
        .exchange().expectStatus().isForbidden();
}
```

## Versioned Docs (Context7)

Query Context7 (`/websites/spring_io_spring-boot`) at the pinned `SPRING_BOOT_VERSION` for `"OAuth2 resource server JWT audience validator"` and `"SecurityFilterChain authorizeHttpRequests"`.
