#!/usr/bin/env python3
"""
jvm-invariant-gate.py: Diff-scoped deterministic invariant checks for Java + Kotlin repos.

Usage: jvm-invariant-gate.py --base REF [--file PATH ...] [--boot-version VER]
       jvm-invariant-gate.py --staged [--file PATH ...] [--boot-version VER]

  --staged  Compare staged index blobs (`git show :<path>`) against HEAD so unstaged WIP
            edits never interfere with a pre-commit run

Enforces BLOCKER invariants on changes introduced since REF (legacy debt at REF is ignored
via multiset diffing, matching static-gate.py):
  1. transactional-on-private      @Transactional on a private method
  2. entity-data-class             @Entity on a Kotlin data class
  3. domain-framework-import       src/main/**/domain/** file importing a framework or adapter/infrastructure
  4. field-injection               @Autowired / @Inject on a field (constructor-param emits WARNING)
  5. edited-migration / deleted-migration / duplicate-migration-version / out-of-order-migration
  6. mock-only-test                @Test method (or test file) calls verify()/coVerify() with zero assertions
  7. javax-on-boot3+               javax.{persistence,validation,servlet}.* import on Boot 3+
  8. removed-security-adapter      WebSecurityConfigurerAdapter usage on Boot 3+
  9. junit4-on-boot3+              org.junit.Test / RunWith in tests on Boot 3+
 10. global-scope-usage            GlobalScope.launch/async/produce/actor/future in prod Kotlin
 11. runblocking-in-suspend        runBlocking called inside a suspend fun in prod Kotlin
 12. run-catching-in-suspend       runCatching inside a suspend fun without CancellationException rethrow or .getOrThrow()
 13. bigdecimal-double-ctor        BigDecimal(<float/double literal>) in prod Java/Kotlin
 14. spring-proxy-self-invocation  Same-class call to @Transactional/@Async/@Cacheable method (bypasses proxy)
 15. jpa-eager-collection          @OneToMany/@ManyToMany with FetchType.EAGER
 16. http-client-no-timeout        RestClient/WebClient/RestTemplate built without timeout configuration
 17. scheduled-without-lock        @Scheduled when Helm replicaCount > 1 without @SchedulerLock / db-scheduler
 18. kotlin-missing-allopen / kotlin-missing-jpa  Kotlin proxy/JPA annotations without compiler plugin
 19. blocking-sleep               Thread.sleep(...) / TimeUnit.<UNIT>.sleep(...) / LockSupport.park* in any JVM source set
 20. missing-request-validation   @RequestBody/@ModelAttribute/@RequestPart request model without @Valid
 21. permit-all-default           anyRequest()/wildcard requestMatchers permitAll/anonymous in Spring Security config
 22. mixed-resilience-stack       Resilience4j and Spring Retry/@EnableResilientMethods mixed in a file or across changed files
 23. catch-swallows-cancellation  catch (Exception/Throwable) inside Kotlin suspend fun without CancellationException rethrow
 24. unsafe-deserialization       ObjectInputStream, Jackson default typing, or unsafe SnakeYAML load in prod code
 25. network-io-in-transaction    Direct broker/HTTP client call inside a @Transactional method body
 26. entity-missing-id            @Entity class in src/main without @Id/@EmbeddedId (subclasses/MappedSuperclass exempt)
 27. jwt-missing-audience-validator  NimbusJwtDecoder.withIssuerLocation/withJwkSetUri or
                                     JwtDecoders/ReactiveJwtDecoders.fromIssuerLocation/fromOidcIssuerLocation
                                     without a visible audience-validating validator
 28. empty-catch-block            Truly empty catch block in src/main (comment-only bodies are allowed)

Diff-scoped WARNINGs (never fail the gate by themselves):
 26. dirties-context-in-test       New @DirtiesContext in src/test/
 27. redundant-constructor-autowired  @Autowired on constructor parameter
 28. domain-time-source          Domain code calls the wall clock directly
 29. unbounded-findall           Production code calls findAll() without bounds
 30. resttemplate-usage          Production code uses maintenance-mode RestTemplate
 31. jpa-implicit-eager          @ManyToOne/@OneToOne without explicit FetchType.LAZY
 32. exception-message-in-handler  Broad @ExceptionHandler leaks raw exception message in response
 33. high-cardinality-metric-tag Unbounded ID/URI/exception message used in Micrometer metric tag
 34. non-static-testcontainer    @Container field is not static / in companion object under @Testcontainers
 35. lock-unsafe-ddl             New SQL migration runs non-CONCURRENTLY index or locking SET NOT NULL on existing table
 36. raw-thread-or-unbounded-executor  Raw Thread / Executors.newCachedThreadPool|newFixedThreadPool in src/main
 37. jwt-audience-validator-unverified  Wired validator is defined in another file; confirm it checks `aud`

Exit codes:
  0  PASS (0 new blockers; warnings may be present)
  1  FAIL (>= 1 new blockers)
  2  ERROR (git error or invalid arguments)
"""

from __future__ import annotations

import argparse
import collections
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from glow_boot import SKIP_DIRS, detect_spring_boot_major, version_tuple  # noqa: E402

JVM_EXTS = {".java", ".kt", ".kts"}
MIGRATION_EXTS = {".sql", ".xml", ".yml", ".yaml", ".json", ".kt", ".java"}
FLYWAY_VERSIONED_RE = re.compile(r"^V(\d+(?:[._]\d+)*)__.*\.(?:sql|kt|java)$")
LIQUIBASE_MASTER_RE = re.compile(r"(?:^|[._-])master\.", re.IGNORECASE)

# Mask Kotlin backtick identifiers (`doesn't save`) before stripping quotes/comments.
KOTLIN_BACKTICK_RE = re.compile(r"`[^`\n]+`")

TRANSACTIONAL_RE = re.compile(r"@Transactional\b")
PROXY_ANNO_RE = re.compile(r"@(?:Transactional|Async|Cacheable)\b")
ALLOPEN_ANNO_RE = re.compile(r"@(?:Transactional|Async|Cacheable|Configuration)\b")
ENTITY_RE = re.compile(r"@Entity\b")
AUTOWIRED_RE = re.compile(r"@(?:(?:field|param):)?(?:Autowired|Inject)\b")
FIELD_ANNOTATION_RE = re.compile(r"@field:(?:Autowired|Inject)\b")
DOMAIN_FORBIDDEN_IMPORT_RE = re.compile(
    r"^\s*import\s+(?:static\s+)?(org\.springframework\.|jakarta\.persistence\.|java\.sql\.|"
    r"org\.hibernate\.|com\.fasterxml\.jackson\.|tools\.jackson\.|org\.apache\.kafka\.|"
    r"jakarta\.servlet\.|jakarta\.ws\.rs\.|okhttp3\.|io\.ktor\.client\.|org\.apache\.hc\.)"
)
DOMAIN_CROSS_LAYER_IMPORT_RE = re.compile(
    r"^\s*import\s+(?:static\s+)?(?P<path>(?:[\w$]+\.)*(?:adapters?|infrastructure))\."
)
KOTLIN_DATA_CLASS_RE = re.compile(r"\bdata\s+class\b")
KOTLIN_PRIVATE_FUN_RE = re.compile(r"\bprivate\b.*\bfun\b")
JAVA_PRIVATE_METHOD_RE = re.compile(r"\bprivate\b[^;={]*\(")
KOTLIN_FIELD_RE = re.compile(r"\b(?:lateinit\s+)?(?:val|var)\b")
KOTLIN_NON_FIELD_RE = re.compile(r"\b(?:fun|constructor|class|interface|object)\b")

VERIFY_CALL_RE = re.compile(
    r"(?:\bMockito\.|\b|(?<!\w)co)[vV]erify(?:Exactly|Order|Sequence|All)?\s*[\({]"
)
ASSERT_CALL_RE = re.compile(
    r"(?:\bassert[A-Z]\w*(?:\s*<[^>]+>)?\s*[\({]|\bassert\s*[\({]|\bshould[A-Z]\w*\b|\.should\b|"
    r"\bexpect[A-Z]\w*(?:\s*<[^>]+>)?\s*[\({]|\.andExpect(?:All)?\s*[\({]|\bstatus\s*\{|\bjsonPath\s*\(|"
    r"\.expectStatus\s*\(|\.expectBody\s*\(|\.isEqualTo\s*\(|\.isInstanceOf\s*\(|\.containsExactly\b|"
    r"\bfail\s*\(|\bconfirmVerified\s*\(|\bstatusCode\s*\()"
)
TEST_ANNOTATION_RE = re.compile(r"@(?:Test|ParameterizedTest|RepeatedTest|TestFactory)\b")
JAVAX_BOOT3_IMPORT_RE = re.compile(
    r"^\s*import\s+(?:static\s+)?(javax\.(?:persistence|validation|servlet)\.)"
)
REMOVED_SECURITY_ADAPTER_RE = re.compile(r"\bWebSecurityConfigurerAdapter\b")
JUNIT4_IMPORT_RE = re.compile(
    r"^\s*import\s+(?:static\s+)?(org\.junit\.Test\b|org\.junit\.runner\.RunWith\b)"
)
GLOBAL_SCOPE_RE = re.compile(
    r"\bGlobalScope\s*\.\s*(?:launch|async|produce|actor|future)\b"
)
SUSPEND_FUN_RE = re.compile(
    r"\bsuspend\s+(?:(?:public|private|protected|internal|override|open|final|abstract|inline|tailrec|operator|infix|external|expect|actual)\s+)*fun\b"
)
RUN_BLOCKING_RE = re.compile(r"\brunBlocking\s*(?:<(?:[^<>]|<[^<>]*>)+>\s*)?[({]")
RUN_CATCHING_RE = re.compile(r"\brunCatching\s*[({]")
CANCELLATION_RETHROW_RE = re.compile(r"\bCancellationException\b")
GET_OR_THROW_RE = re.compile(r"\.\s*getOrThrow\s*\(\s*\)")
FLOAT_LITERAL_PATTERN = (
    r"(?:(?:\d[\d_]*\.[\d_]*|\.[\d_]+)(?:[eE][+-]?\d+)?|\d[\d_]*[eE][+-]?\d+)[fFdD]?"
)
BIGDECIMAL_FLOAT_CTOR_RE = re.compile(
    r"(?P<ctor>new\s+)?(?P<qual>java\.math\.)?\bBigDecimal\s*\(\s*(?P<lit>-?"
    + FLOAT_LITERAL_PATTERN
    + r")\s*\)"
)
DIRTIES_CONTEXT_RE = re.compile(r"@(?:org\.springframework\.test\.annotation\.)?DirtiesContext\b")
THREAD_SLEEP_RE = re.compile(
    r"(?:\bjava\s*\.\s*lang\s*\.\s*)?\bThread\s*\.\s*sleep\s*\("
)
TIME_UNIT_SLEEP_RE = re.compile(
    r"(?:\bjava\s*\.\s*util\s*\.\s*concurrent\s*\.\s*)?\bTimeUnit\s*\.\s*"
    r"(?:NANOSECONDS|MICROSECONDS|MILLISECONDS|SECONDS|MINUTES|HOURS|DAYS)\s*\.\s*sleep\s*\("
)
TIME_UNIT_STATIC_IMPORT_RE = re.compile(
    r"^\s*import\s+(?:static\s+)?java\s*\.\s*util\s*\.\s*concurrent\s*\.\s*TimeUnit\s*\.\s*"
    r"(?:NANOSECONDS|MICROSECONDS|MILLISECONDS|SECONDS|MINUTES|HOURS|DAYS|\*)",
    re.MULTILINE,
)
TIME_UNIT_BARE_SLEEP_RE = re.compile(
    r"(?<![\w.])(?:NANOSECONDS|MICROSECONDS|MILLISECONDS|SECONDS|MINUTES|HOURS|DAYS)"
    r"\s*\.\s*sleep\s*\("
)
THREAD_SLEEP_STATIC_IMPORT_RE = re.compile(
    r"^\s*import\s+(?:static\s+)?java\s*\.\s*lang\s*\.\s*Thread\s*\.\s*(?:sleep|\*)",
    re.MULTILINE,
)
THREAD_ALIAS_IMPORT_RE = re.compile(
    r"^\s*import\s+java\s*\.\s*lang\s*\.\s*Thread\s+as\s+([A-Za-z_]\w*)",
    re.MULTILINE,
)
THREAD_SLEEP_ALIAS_IMPORT_RE = re.compile(
    r"^\s*import\s+java\s*\.\s*lang\s*\.\s*Thread\s*\.\s*sleep\s+as\s+([A-Za-z_]\w*)",
    re.MULTILINE,
)
BARE_SLEEP_CALL_RE = re.compile(r"(?<![\w.])\bsleep\s*\(")
LOCK_SUPPORT_PARK_RE = re.compile(
    r"(?:\bjava\s*\.\s*util\s*\.\s*concurrent\s*\.\s*locks\s*\.\s*)?\bLockSupport\s*\.\s*park(?:Nanos|Until)\s*\("
)
CATCH_BROAD_KT_RE = re.compile(
    r"\bcatch\s*\(\s*[A-Za-z_][A-Za-z0-9_]*\s*:\s*(?:kotlin\s*\.\s*|java\s*\.\s*lang\s*\.\s*)?(?:Exception|Throwable)\s*\)\s*\{"
)
OBJECT_INPUT_STREAM_RE = re.compile(r"\b(?:java\s*\.\s*io\s*\.\s*)?ObjectInputStream\s*\(")
JACKSON_DEFAULT_TYPING_RE = re.compile(
    r"\.\s*enableDefaultTyping(?:AsProperty)?\s*\(|\bLaissezFaireSubTypeValidator\b"
)
SNAKEYAML_UNSAFE_RE = re.compile(r"\bYaml\s*\(\s*\)\s*\.\s*load(?:All|As)?\s*\(")
TX_NETWORK_IO_RE = re.compile(
    r"\b[A-Za-z0-9_]*(?:[Kk]afkaTemplate|[Rr]abbitTemplate|[Jj]msTemplate)\s*\.\s*(?:send|convertAndSend)\s*\("
    r"|\b[A-Za-z0-9_]*(?:[Rr]estClient|[Ww]ebClient|[Rr]estTemplate)\s*\.\s*"
    r"(?:get|post|put|patch|delete|head|options|method|exchange|"
    r"getForObject|getForEntity|postForObject|postForEntity)\s*\("
)
JPA_ENTITY_TYPE_RE = re.compile(r"@(?:Entity|Embeddable|MappedSuperclass)\b")
JPA_TO_ONE_RE = re.compile(
    r"@(?:(?:field|get|property):)?(?:jakarta\s*\.\s*persistence\s*\.\s*)?(?:ManyToOne|OneToOne)\b"
)
FETCH_LAZY_RE = re.compile(r"\bFetchType\s*\.\s*LAZY\b")
CONTROLLER_ADVICE_RE = re.compile(r"@(?:[A-Za-z_][A-Za-z0-9_]*\.)*(?:RestControllerAdvice|ControllerAdvice)\b")
EXCEPTION_HANDLER_RE = re.compile(r"@(?:[A-Za-z_][A-Za-z0-9_]*\.)*ExceptionHandler\b")
BROAD_EXCEPTION_TYPE_RE = re.compile(r"\b(?:Exception|Throwable|RuntimeException)\b")
EXCEPTION_MSG_ACCESS_RE = re.compile(
    r"\b[A-Za-z_][A-Za-z0-9_]*\s*\.\s*(?:getMessage\s*\(\s*\)|message\b)"
)
ERROR_RESPONSE_HINT_RE = re.compile(r"\b(?:ProblemDetail|ResponseEntity|Map\s*\.\s*of|mapOf)\b")
METRIC_TAG_CALL_RE = re.compile(
    r"(?:\b[A-Za-z0-9_]*[Mm]eterRegistry\s*\.\s*(?:counter|timer|summary|gauge)|\bTags\s*\.\s*of|\.\s*lowCardinalityKeyValue)\s*\("
)
HIGH_CARDINALITY_TAG_KEY_RE = re.compile(
    r"""["'](?:user[_.]?id|order[_.]?id|customer[_.]?id|trace[_.]?id|request[_.]?id|account[_.]?id|email|ssn)["']""",
    re.IGNORECASE,
)
HIGH_CARDINALITY_EXPR_RE = re.compile(
    r"\.\s*(?:getRequestURI\s*\(\s*\)|requestURI\b|getMessage\s*\(\s*\))"
)
TESTCONTAINERS_ANNO_RE = re.compile(r"@(?:[A-Za-z_][A-Za-z0-9_]*\.)*Testcontainers\b")
CONTAINER_ANNO_RE = re.compile(r"@(?:[A-Za-z_][A-Za-z0-9_]*\.)*Container\b")
COMPANION_OBJECT_RE = re.compile(r"\bcompanion\s+object\b[^{]*\{")
SQL_CREATE_TABLE_RE = re.compile(
    r"\bCREATE\s+(?:TEMP(?:ORARY)?\s+|UNLOGGED\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:[\w\"`]+\.)?([\w\"`]+)",
    re.IGNORECASE,
)
SQL_CREATE_INDEX_UNSAFE_RE = re.compile(
    r"\bCREATE\s+(?:UNIQUE\s+)?INDEX\s+(?!CONCURRENTLY\b)(?:IF\s+NOT\s+EXISTS\s+)?[\w\"`]+\s+ON\s+(?:ONLY\s+)?(?:[\w\"`]+\.)?([\w\"`]+)",
    re.IGNORECASE,
)
SQL_SET_NOT_NULL_RE = re.compile(
    r"\bALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?(?:[\w\"`]+\.)?([\w\"`]+)\s+ALTER\s+(?:COLUMN\s+)?[\w\"`]+\s+SET\s+NOT\s+NULL\b",
    re.IGNORECASE,
)
CONTROLLER_ANNOTATION_RE = re.compile(r"@(?:[A-Za-z_][A-Za-z0-9_]*\.)*(?:RestController|Controller)\b")
REQUEST_BODY_OR_MODEL_ATTRIBUTE_RE = re.compile(
    r"@(?:org\.springframework\.web\.bind\.annotation\.)?(?:RequestBody|ModelAttribute|RequestPart)\b"
)
VALID_ANNOTATION_RE = re.compile(
    r"@(?:(?:param|field|get|setparam|property):)?(?:[A-Za-z_][A-Za-z0-9_]*\.)*Valid(?:ated)?\b"
)
ANNOTATION_NAME_RE = re.compile(
    r"@[A-Za-z_][A-Za-z0-9_]*(?:\s*\.\s*[A-Za-z_][A-Za-z0-9_]*)*(?::[A-Za-z_][A-Za-z0-9_]*)?"
)
STRING_LITERAL_RE = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'')
MATCHER_CALL_RE = re.compile(r"\b(?:requestMatchers|pathMatchers|antMatchers)\s*\(")
PERMIT_AFTER_RE = re.compile(r"\s*\.\s*(?:permitAll|anonymous)\s*\(")
PERMIT_ALL_DEFAULT_RE = re.compile(
    r"(?:\bany(?:Request|Exchange)\s*\(\s*\)\s*\.\s*(?:permitAll|anonymous)\s*\(|"
    r"\bauthorize\s*\(\s*any(?:Request|Exchange)\s*,\s*(?:permitAll|anonymous)\s*\))"
)
DOMAIN_NOW_CALL_RE = re.compile(
    r"\b(?:Instant|LocalDate|LocalDateTime|ZonedDateTime|OffsetDateTime|LocalTime|Year|YearMonth|MonthDay)"
    r"\s*\.\s*now\s*\("
)
DOMAIN_TIME_OTHER_RE = re.compile(
    r"(?:\bSystem\s*\.\s*(?:currentTimeMillis|nanoTime)\s*\(|"
    r"\bClock\s*\.\s*system(?:UTC|DefaultZone)?\s*\(|"
    r"\bnew\s+(?:java\s*\.\s*util\s*\.\s*)?Date\s*\(|"
    r"\b(?:java\s*\.\s*util\s*\.\s*)?Calendar\s*\.\s*getInstance\s*\()"
)
FIND_ALL_CALL_RE = re.compile(r"\.\s*findAll\s*\(")
FIND_ALL_PAGEABLE_HINT_RE = re.compile(
    r"\b(?:Pageable|PageRequest|PageImpl|Slice|Limit)\b|\b\w*page\w*\b",
    re.IGNORECASE,
)
FIND_ALL_UNPAGED_RE = re.compile(r"\bunpaged\s*\(")
RESILIENCE4J_USAGE_RE = re.compile(
    r"\bio\s*\.\s*github\s*\.\s*resilience4j\s*\."
)
SPRING_RETRY_USAGE_RE = re.compile(
    r"\borg\s*\.\s*springframework\s*\.\s*(?:retry|resilience)\s*\."
)
RESILIENCE4J_GREP_RE = (
    r"io[[:space:]]*\.[[:space:]]*github[[:space:]]*\.[[:space:]]*resilience4j[[:space:]]*\."
)
SPRING_RETRY_GREP_RE = (
    r"org[[:space:]]*\.[[:space:]]*springframework[[:space:]]*\.[[:space:]]*"
    r"(retry|resilience)[[:space:]]*\."
)
RESTTEMPLATE_USAGE_RE = re.compile(r"\bRestTemplate\b")
NON_MODEL_REQUEST_TYPES = {
    "boolean", "byte", "short", "int", "long", "float", "double", "char",
    "Boolean", "Byte", "Short", "Integer", "Long", "Float", "Double", "Character",
    "String", "CharSequence", "StringBuilder", "StringBuffer", "Number",
    "BigInteger", "BigDecimal", "UUID", "URI", "URL", "Locale", "Currency",
    "Instant", "LocalDate", "LocalDateTime", "LocalTime", "OffsetDateTime",
    "OffsetTime", "ZonedDateTime", "Duration", "Period", "ZoneId", "ZoneOffset",
    "Date", "Calendar", "Object", "Map", "HashMap", "LinkedHashMap", "TreeMap",
    "ConcurrentHashMap", "MultiValueMap", "JsonNode", "ObjectNode", "ArrayNode",
    "TextNode", "MultipartFile", "Part", "Resource", "InputStream", "Reader",
    "HttpEntity", "HttpHeaders", "File", "Path",
}
COLLECTION_REQUEST_WRAPPERS = {"List", "Set", "Collection", "Iterable", "Optional", "Array"}
EAGER_COLLECTION_RE = re.compile(
    r"@(?:(?:field|get|property):)?(?:jakarta\s*\.\s*persistence\s*\.\s*)?(?:OneToMany|ManyToMany)\s*\([^)]*FetchType\s*\.\s*EAGER[^)]*\)",
    re.DOTALL,
)
HTTP_CLIENT_BUILD_RE = re.compile(
    r"\b(?:RestClient\s*\.\s*builder\s*\(|WebClient\s*\.\s*builder\s*\(|new\s+RestTemplate\s*\(\s*\))"
)
HTTP_TIMEOUT_HINT_RE = re.compile(
    r"\b(?:connectTimeout|readTimeout|responseTimeout|setConnectTimeout|setReadTimeout|"
    r"ClientHttpRequestFactory|HttpComponentsClientHttpRequestFactory|JdkClientHttpRequestFactory|"
    r"ReactorClientHttpConnector|CONNECT_TIMEOUT_MILLIS|ReadTimeoutHandler|requestFactory)\b"
)
SCHEDULED_RE = re.compile(r"@Scheduled\b")
SHEDLOCK_OR_DBSCHED_RE = re.compile(r"@SchedulerLock\b|\b(?:RecurringTask|OneTimeTask|Tasks\.recurring|SchedulerClient)\b")
ENTITY_ANNO_RE = re.compile(r"@(?:[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)*Entity\b")
JPA_ID_ANNO_RE = re.compile(
    r"@(?:(?:field|get|property|param|setparam):)?(?:[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)*(?:Id|EmbeddedId)\b"
)
JPA_ID_BRACKET_RE = re.compile(r"@(?:\w+:)?\[[^\]]*\b(?:Id|EmbeddedId)\b[^\]]*\]")
JPA_ID_ALIAS_IMPORT_RE = re.compile(
    r"^\s*import\s+(?:jakarta|javax)\.persistence\.(?:Id|EmbeddedId)\s+as\s+(\w+)", re.MULTILINE
)
FOREIGN_ENTITY_IMPORT_RE = re.compile(
    r"^\s*import\s+(?!(?:jakarta|javax)\.persistence\.)[\w.]+\.Entity\s*;?\s*$", re.MULTILINE
)
CONSTRUCTOR_LINE_RE = re.compile(r"(?:(?:public|private|protected|internal)\s+)?constructor\b")
MAPPED_SUPERCLASS_ANNO_RE = re.compile(r"@MappedSuperclass\b")
CLASS_DECL_RE = re.compile(r"\bclass\b")
JWT_DECODER_RE = re.compile(
    r"\b(?:Nimbus(?:Reactive)?JwtDecoder\s*\.\s*(?:withIssuerLocation|withJwkSetUri)"
    r"|(?:Reactive)?JwtDecoders\s*\.\s*(?:fromIssuerLocation|fromOidcIssuerLocation))\s*\("
)
JWT_VALIDATOR_WIRING_RE = re.compile(r"(?<![A-Za-z0-9_])(?:setJwtValidator\s*\(|jwtValidator\s*=)")
JWT_CLAIM_VALIDATOR_AUD_RE = re.compile(
    r"""\bJwtClaimValidator\s*(?:<[^;{}]*>)?\s*\([^;{}]*(?:["']aud["']|\bJwtClaimNames\s*\.\s*AUD\b)"""
)
JWT_AUD_TOKEN_RE = re.compile(
    r"""(?:["']aud["']|\bJwtClaimNames\s*\.\s*AUD\b|\.\s*(?:getAudience\s*\(\s*\)|audience\b))"""
)
JWT_NON_AUDIENCE_CALL_RE = re.compile(
    r"(?:\bJwtValidators\s*\.\s*createDefault(?:WithIssuer)?|\bJwtIssuerValidator|\bJwtTimestampValidator)"
    r"\s*\((?:[^()]|\([^()]*\))*\)"
)
JWT_VALIDATOR_BUILTINS = {
    "new", "Jwt", "JwtValidators", "OAuth2TokenValidator", "DelegatingOAuth2TokenValidator",
    "List", "Arrays", "listOf", "arrayOf",
}
DELEGATING_VALIDATOR_RE = re.compile(r"\bDelegatingOAuth2TokenValidator\s*(?:<[^;{}]*>)?\s*\(")
OAUTH2_VALIDATOR_RE = re.compile(r"\bOAuth2TokenValidator\s*(?:<[^;{}]*>)?\s*(?:\(|\{)")
OAUTH2_VALIDATOR_IMPL_RE = re.compile(r"(?:\bimplements\b|:)\s*[^\n{]*\bOAuth2TokenValidator\b")
CATCH_KEYWORD_RE = re.compile(r"\bcatch\s*\(")
RAW_THREAD_RE = re.compile(r"(?:(?<![\w.$])|\bjava\.lang\.)Thread\s*\(")
KOTLIN_THREAD_LAMBDA_RE = re.compile(r"(?:(?<![\w.$])|\bjava\.lang\.)Thread\s*\{")
KOTLIN_THREAD_BUILDER_IMPORT_RE = re.compile(r"^\s*import\s+kotlin\.concurrent\.(?:thread|\*)\s*$", re.MULTILINE)
KOTLIN_THREAD_BUILDER_RE = re.compile(r"(?<![\w.$])thread\s*[({]")
UNBOUNDED_EXECUTOR_RE = re.compile(
    r"\bExecutors\s*\.\s*(?:newCachedThreadPool|newFixedThreadPool)\s*\("
)
RAW_THREAD_MSG = (
    "raw Thread/ExecutorService creation bypasses Spring lifecycle and observability; "
    "inject a managed TaskExecutor or configure a bounded, named pool with explicit shutdown"
)

WARNING_RULES = {
    "dirties-context-in-test",
    "redundant-constructor-autowired",
    "domain-time-source",
    "unbounded-findall",
    "resttemplate-usage",
    "jpa-implicit-eager",
    "exception-message-in-handler",
    "high-cardinality-metric-tag",
    "non-static-testcontainer",
    "lock-unsafe-ddl",
    "raw-thread-or-unbounded-executor",
    "jwt-audience-validator-unverified",
}
NEW_DECL_LINE_RE = re.compile(
    r"(?:(?:public|private|protected|internal|override|open|final|abstract|sealed|data|value|inline|suspend|companion)\s+)*"
    r"(?:fun|val|var|class|interface|object|typealias|constructor|init)\b"
)


def run_git(*args: str, check: bool = False) -> subprocess.CompletedProcess[str]:
    """Run git, decoding leniently (blobs may be non-UTF-8) and without quoting non-ASCII paths."""
    return subprocess.run(
        ["git", "-c", "core.quotepath=false", *args],
        check=check, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )


def git(*args: str) -> str:
    return run_git(*args, check=True).stdout


def _mask_backticks(text: str) -> str:
    return KOTLIN_BACKTICK_RE.sub(lambda m: "`" + ("_" * (len(m.group(0)) - 2)) + "`", text)


def _blank_non_newlines(segment: str) -> str:
    return re.sub(r"[^\n]", " ", segment)


def _strip_js_tokens(text: str, *, is_kt: bool, strip_strings: bool) -> str:
    """Mask comments (and optionally string/char literals) while preserving offsets and newlines."""
    src = _mask_backticks(text) if is_kt else text
    out: list[str] = []
    i = 0
    n = len(src)

    while i < n:
        ch = src[i]
        if ch == "/" and i + 1 < n and src[i + 1] == "/":
            end = src.find("\n", i)
            if end == -1:
                end = n
            out.append(_blank_non_newlines(src[i:end]))
            i = end
        elif ch == "/" and i + 1 < n and src[i + 1] == "*":
            depth = 1
            end = i + 2
            while end < n and depth > 0:
                if is_kt and src.startswith("/*", end):
                    depth += 1
                    end += 2
                elif src.startswith("*/", end):
                    depth -= 1
                    end += 2
                else:
                    end += 1
            out.append(_blank_non_newlines(src[i:end]))
            i = end
        elif src.startswith('"""', i):
            if is_kt:
                close = src.find('"""', i + 3)
                if close == -1:
                    end = n
                else:
                    end = close + 3
                    while end < n and src[end] == '"':
                        end += 1
            else:
                end = i + 3
                while end < n:
                    if src[end] == "\\":
                        end += 2
                    elif src.startswith('"""', end):
                        end += 3
                        while end < n and src[end] == '"':
                            end += 1
                        break
                    else:
                        end += 1
            segment = src[i:end]
            out.append(_blank_non_newlines(segment) if strip_strings else segment)
            i = end
        elif ch in {'"', "'"}:
            quote = ch
            end = i + 1
            while end < n:
                if src[end] == "\\":
                    end += 2
                elif src[end] == quote:
                    end += 1
                    break
                else:
                    end += 1
            segment = src[i:end]
            out.append(_blank_non_newlines(segment) if strip_strings else segment)
            i = end
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def strip_comments(text: str, is_kt: bool = False) -> str:
    return _strip_js_tokens(text, is_kt=is_kt, strip_strings=False)


def strip_comments_and_strings(text: str, is_kt: bool = False) -> str:
    """Replace comments and string/char literals with spaces while preserving line numbers."""
    return _strip_js_tokens(text, is_kt=is_kt, strip_strings=True)


def _find_suspend_body_span(code: str, after_fun_pos: int) -> tuple[int, int] | None:
    """Locate (start, end) character span of a `suspend fun` body, or None if abstract/no-body."""
    n = len(code)
    pos = after_fun_pos
    paren_depth = 0
    seen_paren = False

    while pos < n:
        ch = code[pos]
        if ch == "(":
            paren_depth += 1
            seen_paren = True
        elif ch == ")":
            paren_depth -= 1
            if seen_paren and paren_depth == 0:
                pos += 1
                break
        elif not seen_paren and ch in "{};":
            return None
        pos += 1
    else:
        return None

    while pos < n:
        ch = code[pos]
        if ch == "{":
            body_start = pos
            depth = 1
            pos += 1
            while pos < n and depth > 0:
                if code[pos] == "{":
                    depth += 1
                elif code[pos] == "}":
                    depth -= 1
                pos += 1
            return body_start, pos
        if ch == "=":
            body_start = pos + 1
            pos += 1
            brace_depth = 0
            p_depth = 0
            saw_non_ws = False
            while pos < n:
                c = code[pos]
                if c == "{":
                    brace_depth += 1
                    saw_non_ws = True
                elif c == "}":
                    if brace_depth == 0:
                        break
                    brace_depth -= 1
                elif c == "(":
                    p_depth += 1
                    saw_non_ws = True
                elif c == ")":
                    p_depth = max(0, p_depth - 1)
                elif c == ";" and brace_depth == 0 and p_depth == 0:
                    break
                elif c == "\n" and brace_depth == 0 and p_depth == 0 and saw_non_ws:
                    look = pos + 1
                    while look < n and code[look] in " \t\r":
                        look += 1
                    if look < n and code[look] in ".?{":
                        pos += 1
                        continue
                    break
                elif not c.isspace():
                    saw_non_ws = True
                pos += 1
            return body_start, pos
        if ch in "};":
            return None
        if ch == "\n":
            look = pos + 1
            while look < n and code[look] in " \t\r":
                look += 1
            if look < n and (code[look] == "@" or NEW_DECL_LINE_RE.match(code, look) is not None):
                return None
        pos += 1
    return None


_KOTLIN_CONTINUATION_TAIL_RE = re.compile(
    r"(?:\.|\?\.|\?:|->|[+\-*/%&|=<>!({\[,])$"
)


def _kotlin_statement_span(code: str, start: int, limit: int) -> tuple[int, int]:
    pos = start
    depth = 0
    while pos < limit:
        ch = code[pos]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            if depth == 0:
                break
            depth -= 1
        elif ch == ";" and depth == 0:
            break
        elif ch == "\n" and depth == 0:
            previous = code[start:pos].rstrip()
            look = pos + 1
            while look < limit and code[look] in " \t\r":
                look += 1
            continues = bool(_KOTLIN_CONTINUATION_TAIL_RE.search(previous)) or (
                look < limit and code[look] in ".?,)"
            )
            if not continues:
                break
        pos += 1
    return start, pos


def _preceding_catch_handles_cancellation(code: str, catch_pos: int, limit_start: int) -> bool:
    """Return True if an earlier catch clause on the same try block handles CancellationException."""
    pos = catch_pos
    while pos > limit_start:
        i = pos - 1
        while i >= limit_start and code[i].isspace():
            i -= 1
        if i < limit_start or code[i] != "}":
            return False
        depth = 1
        i -= 1
        while i >= limit_start and depth > 0:
            if code[i] == "}":
                depth += 1
            elif code[i] == "{":
                depth -= 1
            i -= 1
        if depth != 0:
            return False
        # i now points just before '{'; expect ') ... catch'
        while i >= limit_start and code[i].isspace():
            i -= 1
        if i < limit_start or code[i] != ")":
            return False
        close_paren = i
        p_depth = 1
        i -= 1
        while i >= limit_start and p_depth > 0:
            if code[i] == ")":
                p_depth += 1
            elif code[i] == "(":
                p_depth -= 1
            i -= 1
        if p_depth != 0:
            return False
        open_paren = i + 1
        j = i
        while j >= limit_start and code[j].isspace():
            j -= 1
        kw_start = j - 4
        if kw_start < limit_start or code[kw_start : j + 1] != "catch":
            return False
        if kw_start > limit_start and (code[kw_start - 1].isalnum() or code[kw_start - 1] == "_"):
            return False
        if CANCELLATION_RETHROW_RE.search(code, open_paren, close_paren + 1):
            return True
        pos = kw_start
    return False


def scan_kotlin_coroutines(content: str) -> list[tuple[int, str, str]]:
    """Scan non-test Kotlin source for GlobalScope, runBlocking, runCatching, and broad catch in suspend fun."""
    code = strip_comments_and_strings(content, is_kt=True)
    out: list[tuple[int, str, str]] = []

    for m in GLOBAL_SCOPE_RE.finditer(code):
        lineno = code.count("\n", 0, m.start()) + 1
        out.append(
            (
                lineno,
                "global-scope-usage",
                "GlobalScope breaks structured concurrency; use coroutineScope or an injected lifecycle-bound CoroutineScope",
            )
        )

    seen_rb: set[int] = set()
    seen_rc: set[int] = set()
    seen_catch: set[int] = set()
    for fm in SUSPEND_FUN_RE.finditer(code):
        span = _find_suspend_body_span(code, fm.end())
        if span is None:
            continue
        body_start, body_end = span
        for rbm in RUN_BLOCKING_RE.finditer(code, body_start, body_end):
            if rbm.start() in seen_rb:
                continue
            seen_rb.add(rbm.start())
            lineno = code.count("\n", 0, rbm.start()) + 1
            out.append(
                (
                    lineno,
                    "runblocking-in-suspend",
                    "runBlocking inside a suspend function blocks the coroutine thread; use coroutineScope or withContext instead",
                )
            )

        for rcm in RUN_CATCHING_RE.finditer(code, body_start, body_end):
            if rcm.start() in seen_rc:
                continue
            seen_rc.add(rcm.start())
            stmt_start, stmt_end = _kotlin_statement_span(code, rcm.start(), body_end)
            if CANCELLATION_RETHROW_RE.search(code, stmt_start, stmt_end):
                continue
            if GET_OR_THROW_RE.search(code, stmt_start, stmt_end):
                continue
            lineno = code.count("\n", 0, rcm.start()) + 1
            out.append(
                (
                    lineno,
                    "run-catching-in-suspend",
                    "runCatching inside a suspend function swallows CancellationException and breaks structured "
                    "cancellation; use try/catch and rethrow CancellationException (or close with .getOrThrow())",
                )
            )

        for cm in CATCH_BROAD_KT_RE.finditer(code, body_start, body_end):
            if cm.start() in seen_catch:
                continue
            seen_catch.add(cm.start())
            c_span = _extract_brace_block(code, cm.end() - 1)
            if c_span is None:
                continue
            c_start, c_end = c_span
            if CANCELLATION_RETHROW_RE.search(code, c_start, c_end):
                continue
            if _preceding_catch_handles_cancellation(code, cm.start(), body_start):
                continue
            lineno = code.count("\n", 0, cm.start()) + 1
            out.append(
                (
                    lineno,
                    "catch-swallows-cancellation",
                    "catching Exception/Throwable inside a suspend function swallows CancellationException; "
                    "catch and rethrow CancellationException first",
                )
            )

    return out


def scan_bigdecimal_float_ctor(code: str) -> list[tuple[int, str, str]]:
    """Flag BigDecimal built from a binary floating-point literal (string/integer forms are safe)."""
    out: list[tuple[int, str, str]] = []
    for m in BIGDECIMAL_FLOAT_CTOR_RE.finditer(code):
        if not m.group("ctor") and not m.group("qual"):
            prev = code[m.start() - 1] if m.start() > 0 else ""
            if prev and (prev.isalnum() or prev in "_$."):
                continue
        literal = m.group("lit")
        lineno = code.count("\n", 0, m.start()) + 1
        out.append(
            (
                lineno,
                "bigdecimal-double-ctor",
                f"`BigDecimal({literal})` converts a binary floating-point literal and inherits its rounding error; "
                f"use `BigDecimal.valueOf({literal})` or a string literal",
            )
        )
    return out


def _extract_brace_block(code: str, open_brace_pos: int) -> tuple[int, int] | None:
    if open_brace_pos < 0 or open_brace_pos >= len(code) or code[open_brace_pos] != "{":
        return None
    depth = 1
    pos = open_brace_pos + 1
    n = len(code)
    while pos < n and depth > 0:
        if code[pos] == "{":
            depth += 1
        elif code[pos] == "}":
            depth -= 1
        pos += 1
    return open_brace_pos, pos


def scan_mock_only_tests(code: str) -> list[tuple[int, str, str]]:
    """Flag @Test methods (or whole file if no @Test annotation) that call verify/coVerify with zero assertions."""
    out: list[tuple[int, str, str]] = []
    test_annos = list(TEST_ANNOTATION_RE.finditer(code))
    if not test_annos:
        if VERIFY_CALL_RE.search(code) and not ASSERT_CALL_RE.search(code):
            out.append((1, "mock-only-test", "test calls verify()/coVerify()/Mockito.verify with zero assertions"))
        return out

    checked_any = False
    for m in test_annos:
        # Find the opening `{` of this test method body before the next @Test
        brace_pos = code.find("{", m.end())
        if brace_pos == -1:
            continue
        span = _extract_brace_block(code, brace_pos)
        if span is None:
            continue
        checked_any = True
        b_start, b_end = span
        body = code[b_start:b_end]
        if VERIFY_CALL_RE.search(body) and not ASSERT_CALL_RE.search(body):
            lineno = code.count("\n", 0, m.start()) + 1
            out.append((lineno, "mock-only-test", "test calls verify()/coVerify()/Mockito.verify with zero assertions"))

    if not checked_any and VERIFY_CALL_RE.search(code) and not ASSERT_CALL_RE.search(code):
        out.append((1, "mock-only-test", "test calls verify()/coVerify()/Mockito.verify with zero assertions"))
    return out


def scan_self_invocation(code: str, is_kt: bool) -> list[tuple[int, str, str]]:
    """Detect same-class calls to @Transactional/@Async/@Cacheable methods (Spring AOP proxy bypass)."""
    lines = code.splitlines()
    proxied_methods: dict[str, int] = {}
    for i, raw in enumerate(lines):
        if not PROXY_ANNO_RE.search(raw):
            continue
        target_line = _annotated_declaration(lines, i)
        if target_line is None:
            continue
        t_idx, t_decl = target_line
        if is_kt:
            m = re.search(r"\bfun\s+(?:<[^>]+>\s*)?([A-Za-z_][A-Za-z0-9_]*)\s*\(", t_decl)
        else:
            m = re.search(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\([^)]*\)\s*(?:throws\b[^{]*)?\{?", t_decl)
            if m and m.group(1) in {"class", "interface", "enum", "record", "if", "for", "while", "switch", "catch"}:
                m = None
        if m:
            proxied_methods[m.group(1)] = t_idx + 1

    if not proxied_methods:
        return []

    out: list[tuple[int, str, str]] = []
    for name, decl_line in proxied_methods.items():
        # Find bare `name(` or `this.name(` calls outside the declaration line itself
        pat = re.compile(rf"(?:(?:\bthis\s*\.\s*)|(?<![A-Za-z0-9_$.]))\b{re.escape(name)}\s*\(")
        for idx, line in enumerate(lines, start=1):
            if idx == decl_line:
                continue
            # Ignore method declarations/overrides with the same name
            if re.search(rf"\bfun\s+{re.escape(name)}\s*\(", line):
                continue
            if re.search(rf"\b(?:public|private|protected|override|open|final|void)\b.*\b{re.escape(name)}\s*\(", line):
                continue
            if pat.search(line):
                out.append(
                    (
                        idx,
                        "spring-proxy-self-invocation",
                        f"same-class call to `{name}()` bypasses Spring AOP proxy (@Transactional/@Async/@Cacheable); "
                        "extract the proxied method to a separate bean",
                    )
                )
    return out


def is_test_path(rel_path: str) -> bool:
    p = Path(rel_path)
    parts = p.parts
    if "test" in parts:
        return True
    # Any Gradle/Maven non-main source set: src/integrationTest/, src/testFixtures/, src/it/, etc.
    for i in range(len(parts) - 1):
        if parts[i] == "src" and parts[i + 1] != "main":
            return True
    name = p.name
    return any(
        name.endswith(suffix)
        for suffix in ("Test.kt", "Test.java", "Tests.kt", "Tests.java", "IT.kt", "IT.java", "Spec.kt")
    )


def is_src_test_path(rel_path: str) -> bool:
    parts = Path(rel_path).parts
    return any(parts[i : i + 2] == ("src", "test") for i in range(len(parts) - 1))


def _load_agents_domain_packages(repo_root: Path, staged: bool = False) -> list[str]:
    if staged:
        txt = read_index_text("AGENTS.md")
        if txt is None:
            return []
    else:
        agents = repo_root / "AGENTS.md"
        if not agents.is_file():
            return []
        try:
            txt = agents.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return []
    m = re.search(r"domain-packages\s*:\s*([^\n]+)", txt, re.IGNORECASE)
    if not m:
        return []
    return [tok.strip().strip("`") for tok in re.split(r"[,\s]+", m.group(1)) if tok.strip()]


def is_domain_path(rel_path: str, extra_domain_packages: list[str] | None = None) -> bool:
    p = Path(rel_path)
    if p.suffix == ".kts":
        return False
    if is_test_path(rel_path):
        return False
    parts = p.parts
    if extra_domain_packages:
        norm = rel_path.replace("\\", "/")
        for pkg in extra_domain_packages:
            pkg_path = pkg.replace(".", "/").strip("/")
            if pkg_path and f"/{pkg_path}/" in f"/{norm}":
                return True
    if "src" in parts:
        return any(parts[i : i + 2] == ("src", "main") for i in range(len(parts) - 1)) and "domain" in parts
    return "domain" in parts


def is_immutable_migration(rel_path: str) -> bool:
    p = Path(rel_path)
    if p.suffix.lower() not in MIGRATION_EXTS:
        return False
    norm = rel_path.replace("\\", "/")
    name = p.name
    # Flyway versioned migrations ONLY (V<n>__*.{sql,kt,java}); repeatable R__*, undo U<n>__*, and callbacks (afterMigrate.sql) are editable
    if FLYWAY_VERSIONED_RE.match(name):
        return True
    if (
        "/db/changelog/" in f"/{norm}"
        or "/db/changelogs/" in f"/{norm}"
        or "/liquibase/" in f"/{norm}"
    ):
        if p.suffix.lower() in {".kt", ".java"}:
            return False
        if LIQUIBASE_MASTER_RE.search(name):
            return False
        return True
    return False


HELM_VALUES_PATTERNS = (
    "helm/**/values*.yaml", "helm/**/values*.yml", "charts/**/values*.yaml",
    "charts/**/values*.yml", "deploy/**/values*.y*ml",
)


def _glob_re(pattern: str) -> re.Pattern[str]:
    """Compile a pathlib-style glob (`**/` matches zero or more directories) for index paths."""
    out: list[str] = []
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("^" + "".join(out) + "$")


def _detect_helm_multi_replica(repo_root: Path, staged: bool = False) -> bool:
    texts: list[str | None] = []
    if staged:
        r = run_git("ls-files", "-z")
        rels = [p for p in r.stdout.split("\0") if p] if r.returncode == 0 else []
        patterns = [_glob_re(p) for p in HELM_VALUES_PATTERNS]
        texts = [
            read_index_text(rel) for rel in rels if any(rx.match(rel) for rx in patterns)
        ]
    else:
        for pattern in HELM_VALUES_PATTERNS:
            for f in repo_root.glob(pattern):
                if not f.is_file():
                    continue
                try:
                    texts.append(f.read_text(encoding="utf-8", errors="ignore"))
                except OSError:
                    continue
    for txt in texts:
        if txt is None:
            continue
        m = re.search(r"^\s*replicaCount\s*:\s*(\d+)", txt, re.MULTILINE)
        if m and int(m.group(1)) > 1:
            return True
    return False


def _detect_kotlin_compiler_plugins(
    repo_root: Path, target_files: list[str] | None = None, staged: bool = False
) -> tuple[bool, bool, bool]:
    """Return (has_kotlin_build, has_allopen_spring, has_jpa_noarg) across root, submodules, buildSrc, and catalogs."""

    def _read(p: Path) -> str:
        if staged:
            try:
                return read_index_text(p.relative_to(repo_root).as_posix()) or ""
            except ValueError:
                return ""
        try:
            return p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return ""

    candidate_dirs: list[Path] = []
    seen_dirs: set[Path] = set()

    def _add_dir(d: Path) -> None:
        r = d.resolve()
        if r not in seen_dirs and r.is_dir():
            seen_dirs.add(r)
            candidate_dirs.append(r)

    _add_dir(repo_root)
    if target_files:
        for rel in target_files:
            cur = (repo_root / rel).resolve().parent
            while cur != repo_root.parent and len(cur.parts) >= len(repo_root.parts):
                _add_dir(cur)
                if cur == repo_root:
                    break
                cur = cur.parent
    try:
        for child in sorted(repo_root.iterdir()):
            if child.is_dir() and not child.is_symlink() and child.name not in SKIP_DIRS and not child.name.startswith("."):
                _add_dir(child)
    except OSError:
        pass

    build_texts: list[str] = []
    for d in candidate_dirs:
        for name in ("build.gradle.kts", "build.gradle", "pom.xml"):
            p = d / name
            if p.is_file():
                build_texts.append(_read(p))
        gdir = d / "gradle"
        if gdir.is_dir():
            for toml in sorted(gdir.glob("*.versions.toml")):
                build_texts.append(_read(toml))
    build_src = repo_root / "buildSrc"
    if build_src.is_dir():
        for sub in sorted(build_src.rglob("*.gradle*")):
            if sub.is_file():
                build_texts.append(_read(sub))
    if not build_texts:
        return False, True, True
    combined = "\n".join(build_texts)
    has_kotlin = bool(
        re.search(r"kotlin-maven-plugin|org\.jetbrains\.kotlin\.jvm|kotlin\(\s*\"jvm\"\s*\)", combined)
    )
    if not has_kotlin:
        return False, True, True
    has_allopen = bool(
        re.search(
            r"plugin\.spring|kotlin\(\s*\"plugin\.spring\"\s*\)|kotlin-spring|allopen|<plugin>spring</plugin>|libs\.plugins\.kotlin\.spring",
            combined,
        )
    )
    has_jpa = bool(
        re.search(
            r"plugin\.jpa|kotlin\(\s*\"plugin\.jpa\"\s*\)|kotlin-jpa|noarg|<plugin>jpa</plugin>|libs\.plugins\.kotlin\.jpa",
            combined,
        )
    )
    return True, has_allopen, has_jpa


def _kotlin_entity_has_noarg_ctor(lines: list[str], class_idx: int) -> bool:
    """Return True if a Kotlin @Entity class already has a JVM no-arg constructor (explicit or all-defaulted primary ctor)."""
    if re.search(r"\bconstructor\s*\(\s*\)", "\n".join(lines[class_idx : min(len(lines), class_idx + 80)])):
        return True
    joined = "\n".join(lines[class_idx : min(len(lines), class_idx + 25)])
    m = re.search(
        r"\bclass\s+[A-Za-z_][A-Za-z0-9_]*\s*(?:<[^>]+>\s*)?(?:(?:public|protected|internal|private)\s+constructor\s*)?([({])",
        joined,
    )
    if not m:
        return False
    if m.group(1) == "{":
        return True
    start = m.end() - 1
    depth = 0
    end = start
    while end < len(joined):
        if joined[end] == "(":
            depth += 1
        elif joined[end] == ")":
            depth -= 1
            if depth == 0:
                break
        end += 1
    params_str = joined[start + 1 : end].strip()
    if not params_str:
        return True
    params: list[str] = []
    buf: list[str] = []
    d = 0
    for ch in params_str:
        if ch in "(<":
            d += 1
        elif ch in ")>":
            d = max(0, d - 1)
        elif ch == "," and d == 0:
            p = "".join(buf).strip()
            if p:
                params.append(p)
            buf = []
            continue
        buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        params.append(tail)
    return bool(params) and all("=" in p for p in params)


def _strip_one_annotation(s: str) -> tuple[str, int]:
    m = re.match(r"^@\w+(?:\s*\.\s*\w+)*(?::\w+)?", s)
    if not m:
        return s, 0
    pos = m.end()
    while pos < len(s) and s[pos].isspace():
        pos += 1
    if pos < len(s) and s[pos] == "(":
        depth = 0
        while pos < len(s):
            if s[pos] == "(":
                depth += 1
            elif s[pos] == ")":
                depth -= 1
                if depth == 0:
                    pos += 1
                    break
            pos += 1
        if depth > 0:
            return "", depth
    return s[pos:].strip(), 0


def strip_leading_annotations(line: str) -> str:
    s = line.strip()
    while s.startswith("@"):
        rem, unclosed = _strip_one_annotation(s)
        if unclosed > 0:
            return ""
        if rem == s:
            break
        s = rem
    return s


def _annotated_declaration(lines: list[str], idx: int) -> tuple[int, str] | None:
    same_line_decl = strip_leading_annotations(lines[idx].strip())
    return (idx, same_line_decl) if same_line_decl else next_declaration_line(lines, idx)


def next_declaration_line(lines: list[str], start_idx: int, max_lookahead: int = 12) -> tuple[int, str] | None:
    s0 = lines[start_idx].strip()
    paren_depth = 0
    while s0.startswith("@"):
        s0, unclosed = _strip_one_annotation(s0)
        if unclosed > 0:
            paren_depth = unclosed
            break

    limit = min(len(lines), start_idx + max_lookahead + 1)
    for idx in range(start_idx + 1, limit):
        s = lines[idx].strip()
        if not s:
            continue
        if paren_depth > 0:
            for ch in s:
                if ch == "(":
                    paren_depth += 1
                elif ch == ")":
                    paren_depth -= 1
                    if paren_depth == 0:
                        break
            continue
        if s.startswith("@"):
            cur = s
            while cur.startswith("@"):
                cur, unclosed = _strip_one_annotation(cur)
                if unclosed > 0:
                    paren_depth = unclosed
                    break
            if paren_depth == 0 and cur:
                return idx, cur
            continue
        return idx, s
    return None


def _paren_depth_at_line_starts(code_no_strings: str) -> list[int]:
    """Return paren depth at the beginning of each line (0-based index)."""
    depths: list[int] = []
    depth = 0
    for line in code_no_strings.splitlines():
        depths.append(depth)
        for ch in line:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth = max(0, depth - 1)
    return depths


def _find_closing_paren(code: str, open_pos: int) -> int | None:
    depth = 0
    for i in range(open_pos, len(code)):
        ch = code[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i
    return None


def _enclosing_paren_span(code: str, pos: int) -> tuple[int, int] | None:
    """Return the (open, close) positions of the innermost paren pair enclosing pos."""
    depth = 0
    open_pos = -1
    i = pos - 1
    while i >= 0:
        ch = code[i]
        if ch == ")":
            depth += 1
        elif ch == "(":
            if depth == 0:
                open_pos = i
                break
            depth -= 1
        i -= 1
    if open_pos < 0:
        return None
    depth = 0
    i = open_pos
    while i < len(code):
        ch = code[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return open_pos, i
        i += 1
    return None


def _parameter_segment(code: str, open_pos: int, close_pos: int, pos: int) -> str:
    """Return the comma-separated parameter containing pos inside a parameter list."""
    depth = 0
    seg_start = open_pos + 1
    i = open_pos + 1
    while i < close_pos:
        ch = code[i]
        if ch in "([{<":
            depth += 1
        elif ch in ")]}>":
            depth = max(0, depth - 1)
        elif ch == "," and depth == 0:
            if pos < i:
                return code[seg_start:i]
            seg_start = i + 1
        i += 1
    return code[seg_start:close_pos]


def _strip_parameter_annotations(segment: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(segment):
        if segment[i] != "@":
            out.append(segment[i])
            i += 1
            continue
        match = ANNOTATION_NAME_RE.match(segment, i)
        if match is None:
            out.append(segment[i])
            i += 1
            continue
        i = match.end()
        while i < len(segment) and segment[i].isspace():
            i += 1
        if i < len(segment) and segment[i] == "(":
            depth = 0
            while i < len(segment):
                if segment[i] == "(":
                    depth += 1
                elif segment[i] == ")":
                    depth -= 1
                    if depth == 0:
                        i += 1
                        break
                i += 1
        out.append(" ")
    return "".join(out)


def _top_level_colon(text: str) -> int:
    depth = 0
    for index, ch in enumerate(text):
        if ch in "<([":
            depth += 1
        elif ch in ">)]":
            depth = max(0, depth - 1)
        elif ch == ":" and depth == 0:
            return index
    return -1


def _parameter_type(segment: str) -> str | None:
    text = _strip_parameter_annotations(segment).strip()
    text = re.sub(r"^(?:final|val|var)\s+", "", text)
    colon = _top_level_colon(text)
    if colon >= 0:
        type_part = text[colon + 1 :]
        equal = type_part.find("=")
        if equal >= 0:
            type_part = type_part[:equal]
    else:
        match = re.match(r"^(.*?)([A-Za-z_$][\w$]*)\s*$", text, re.DOTALL)
        if match is None:
            return None
        type_part = match.group(1)
    type_part = type_part.strip()
    return type_part or None


def _is_non_model_request_type(type_part: str | None) -> bool:
    if type_part is None:
        return False
    text = type_part.strip().rstrip("?").strip()
    while text.endswith("[]"):
        text = text[:-2].strip()
    if text.endswith("..."):
        text = text[:-3].strip()
    raw, _, generic = text.partition("<")
    raw = raw.strip().split(".")[-1].strip()
    if raw in COLLECTION_REQUEST_WRAPPERS:
        if not generic:
            return True
        inner = generic.rsplit(">", 1)[0]
        parts = _split_top_level(inner, ",")
        return bool(parts) and all(_is_non_model_request_type(part) for part in parts)
    return raw in NON_MODEL_REQUEST_TYPES


def _split_top_level(text: str, separator: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    start = 0
    for index, ch in enumerate(text):
        if ch in "<([{":
            depth += 1
        elif ch in ">)]}":
            depth = max(0, depth - 1)
        elif ch == separator and depth == 0:
            parts.append(text[start:index].strip())
            start = index + 1
    tail = text[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def scan_request_validation(code: str) -> list[tuple[int, str, str]]:
    """Flag controller request-model parameters missing @Valid."""
    if not CONTROLLER_ANNOTATION_RE.search(code):
        return []
    out: list[tuple[int, str, str]] = []
    for match in REQUEST_BODY_OR_MODEL_ATTRIBUTE_RE.finditer(code):
        span = _enclosing_paren_span(code, match.start())
        if span is None:
            continue
        open_pos, close_pos = span
        segment = _parameter_segment(code, open_pos, close_pos, match.start())
        if VALID_ANNOTATION_RE.search(segment):
            continue
        if _is_non_model_request_type(_parameter_type(segment)):
            continue
        lineno = code.count("\n", 0, match.start()) + 1
        out.append(
            (
                lineno,
                "missing-request-validation",
                "`@RequestBody`/`@ModelAttribute`/`@RequestPart` request model is missing `@Valid`; "
                "Bean Validation annotations are ignored without it",
            )
        )
    return out


def scan_unbounded_findall(code: str) -> list[tuple[int, str, str]]:
    """Flag production findAll calls without a Pageable/Slice bound."""
    out: list[tuple[int, str, str]] = []
    for match in FIND_ALL_CALL_RE.finditer(code):
        open_pos = match.end() - 1
        close_pos = _find_closing_paren(code, open_pos)
        if close_pos is None:
            continue
        args = code[open_pos + 1 : close_pos].strip()
        bounded = bool(args) and bool(FIND_ALL_PAGEABLE_HINT_RE.search(args))
        if bounded and not FIND_ALL_UNPAGED_RE.search(args):
            continue
        lineno = code.count("\n", 0, match.start()) + 1
        out.append(
            (
                lineno,
                "unbounded-findall",
                "unbounded `findAll` call in production code; use a bounded query, Pageable/Slice, "
                "or keyset pagination",
            )
        )
    return out


def scan_wildcard_permit_all(code_no_strings: str, cleaned: str) -> list[tuple[int, str, str]]:
    """Flag permitAll/anonymous on a wildcard-all requestMatchers/pathMatchers/antMatchers call."""
    out: list[tuple[int, str, str]] = []
    for match in MATCHER_CALL_RE.finditer(code_no_strings):
        open_pos = match.end() - 1
        close_pos = _find_closing_paren(code_no_strings, open_pos)
        if close_pos is None or not PERMIT_AFTER_RE.match(code_no_strings, close_pos + 1):
            continue
        args = cleaned[open_pos + 1 : close_pos]
        literals = [token[1:-1] for token in STRING_LITERAL_RE.findall(args)]
        if not any(path in {"**", "/**"} for path in literals):
            continue
        lineno = code_no_strings.count("\n", 0, match.start()) + 1
        out.append(
            (
                lineno,
                "permit-all-default",
                "wildcard-all `requestMatchers` with `permitAll()`/`anonymous()` disables "
                "deny-by-default; allow explicit public paths and authenticate or deny unmatched paths",
            )
        )
    return out


def scan_domain_time_source(code: str) -> list[tuple[int, str, str]]:
    """Flag direct wall-clock calls in domain files, allowing injected Clock arguments."""
    message = (
        "domain logic calls the wall clock directly; inject a Clock (or pass an Instant) "
        "so tests control time"
    )
    out: list[tuple[int, str, str]] = []
    for match in DOMAIN_NOW_CALL_RE.finditer(code):
        open_pos = match.end() - 1
        close_pos = _find_closing_paren(code, open_pos)
        if close_pos is None:
            continue
        args = code[open_pos + 1 : close_pos]
        if args.strip() and re.search(r"\b(?:clock|Clock)\b", args):
            continue
        lineno = code.count("\n", 0, match.start()) + 1
        out.append((lineno, "domain-time-source", message))
    for match in DOMAIN_TIME_OTHER_RE.finditer(code):
        lineno = code.count("\n", 0, match.start()) + 1
        out.append((lineno, "domain-time-source", message))
    return out


def _line_start_offsets(code: str) -> list[int]:
    offsets = [0]
    for idx, ch in enumerate(code):
        if ch == "\n":
            offsets.append(idx + 1)
    return offsets


def _method_body_span_from_offset(code: str, start_offset: int, *, is_kt: bool) -> tuple[int, int] | None:
    """Locate the body span ({ ... } or Kotlin '= ...') of a method declaration starting at start_offset."""
    n = len(code)
    pos = start_offset
    paren_depth = 0
    seen_paren = False
    while pos < n:
        ch = code[pos]
        if ch == "(":
            paren_depth += 1
            seen_paren = True
        elif ch == ")":
            paren_depth -= 1
            if seen_paren and paren_depth == 0:
                pos += 1
                break
        elif not seen_paren and ch in "{};":
            return None
        pos += 1
    else:
        return None

    while pos < n:
        ch = code[pos]
        if ch == "{":
            return _extract_brace_block(code, pos)
        if is_kt and ch == "=":
            return _kotlin_statement_span(code, pos + 1, n)
        if ch in "};":
            return None
        pos += 1
    return None


def scan_unsafe_deserialization(code: str) -> list[tuple[int, str, str]]:
    """Flag ObjectInputStream, Jackson default typing, and unsafe SnakeYAML load in production code."""
    out: list[tuple[int, str, str]] = []
    checks = (
        (OBJECT_INPUT_STREAM_RE, "`ObjectInputStream` performs unsafe Java deserialization; use JSON/Protobuf with an explicit DTO"),
        (JACKSON_DEFAULT_TYPING_RE, "Jackson default typing (`enableDefaultTyping` / `LaissezFaireSubTypeValidator`) enables polymorphic RCE; use explicit `@JsonSubTypes` or a restricted `PolymorphicTypeValidator`"),
        (SNAKEYAML_UNSAFE_RE, "SnakeYAML `new Yaml().load(...)` instantiates arbitrary classes; pass `SafeConstructor` / `LoaderOptions`"),
    )
    for pattern, msg in checks:
        for match in pattern.finditer(code):
            lineno = code.count("\n", 0, match.start()) + 1
            out.append((lineno, "unsafe-deserialization", msg))
    return out


def scan_network_io_in_transaction(code: str, *, is_kt: bool) -> list[tuple[int, str, str]]:
    """Flag direct broker or HTTP client calls inside a method-level @Transactional body."""
    lines = code.splitlines()
    offsets = _line_start_offsets(code)
    out: list[tuple[int, str, str]] = []
    seen_hits: set[int] = set()

    for i, raw in enumerate(lines):
        if not TRANSACTIONAL_RE.search(raw):
            continue
        target_line = _annotated_declaration(lines, i)
        if target_line is None:
            continue
        t_idx, t_decl = target_line
        if re.search(r"\b(?:class|interface|object|record|enum)\b", t_decl):
            continue
        if is_kt and not re.search(r"\bfun\b", t_decl):
            continue
        decl_offset = offsets[t_idx] if t_idx < len(offsets) else len(code)
        span = _method_body_span_from_offset(code, decl_offset, is_kt=is_kt)
        if span is None:
            continue
        b_start, b_end = span
        for m in TX_NETWORK_IO_RE.finditer(code, b_start, b_end):
            if m.start() in seen_hits:
                continue
            seen_hits.add(m.start())
            lineno = code.count("\n", 0, m.start()) + 1
            out.append(
                (
                    lineno,
                    "network-io-in-transaction",
                    "direct broker/HTTP network I/O inside `@Transactional` pins the DB connection and risks dual-write loss; "
                    "use an outbox or perform remote calls outside the transaction",
                )
            )
    return out


def scan_jpa_implicit_eager(code: str) -> list[tuple[int, str, str]]:
    """Warn on @ManyToOne/@OneToOne without explicit FetchType.LAZY (JPA defaults both to EAGER)."""
    if not JPA_ENTITY_TYPE_RE.search(code):
        return []
    out: list[tuple[int, str, str]] = []
    for match in JPA_TO_ONE_RE.finditer(code):
        pos = match.end()
        while pos < len(code) and code[pos].isspace():
            pos += 1
        is_lazy = False
        if pos < len(code) and code[pos] == "(":
            close_pos = _find_closing_paren(code, pos)
            if close_pos is not None and FETCH_LAZY_RE.search(code, pos, close_pos + 1):
                is_lazy = True
        if not is_lazy:
            lineno = code.count("\n", 0, match.start()) + 1
            out.append(
                (
                    lineno,
                    "jpa-implicit-eager",
                    "`@ManyToOne`/`@OneToOne` defaults to `FetchType.EAGER`; declare `fetch = FetchType.LAZY` explicitly",
                )
            )
    return out


def scan_exception_message_in_handler(code: str, *, is_kt: bool) -> list[tuple[int, str, str]]:
    """Warn when a broad @ExceptionHandler returns raw exception message text in the HTTP error body."""
    if not CONTROLLER_ADVICE_RE.search(code):
        return []
    lines = code.splitlines()
    offsets = _line_start_offsets(code)
    out: list[tuple[int, str, str]] = []
    seen: set[int] = set()

    for i, raw in enumerate(lines):
        if not EXCEPTION_HANDLER_RE.search(raw):
            continue
        target_line = _annotated_declaration(lines, i)
        if target_line is None:
            continue
        t_idx, t_decl = target_line
        header = raw + "\n" + t_decl
        if not BROAD_EXCEPTION_TYPE_RE.search(header):
            continue
        decl_offset = offsets[t_idx] if t_idx < len(offsets) else len(code)
        span = _method_body_span_from_offset(code, decl_offset, is_kt=is_kt)
        if span is None:
            continue
        b_start, b_end = span
        body = code[b_start:b_end]
        if not ERROR_RESPONSE_HINT_RE.search(body):
            continue
        for m in EXCEPTION_MSG_ACCESS_RE.finditer(code, b_start, b_end):
            if m.start() in seen:
                continue
            seen.add(m.start())
            lineno = code.count("\n", 0, m.start()) + 1
            out.append(
                (
                    lineno,
                    "exception-message-in-handler",
                    "broad `@ExceptionHandler` exposes raw exception message in HTTP response; return a controlled message and log details server-side",
                )
            )
    return out


def scan_high_cardinality_metric_tags(cleaned: str) -> list[tuple[int, str, str]]:
    """Warn when Micrometer metric calls receive obvious unbounded ID/URI/exception tags."""
    out: list[tuple[int, str, str]] = []
    for match in METRIC_TAG_CALL_RE.finditer(cleaned):
        open_pos = match.end() - 1
        close_pos = _find_closing_paren(cleaned, open_pos)
        if close_pos is None:
            continue
        args = cleaned[open_pos + 1 : close_pos]
        if HIGH_CARDINALITY_TAG_KEY_RE.search(args) or HIGH_CARDINALITY_EXPR_RE.search(args):
            lineno = cleaned.count("\n", 0, match.start()) + 1
            out.append(
                (
                    lineno,
                    "high-cardinality-metric-tag",
                    "unbounded metric tag cardinality (ID, raw URI, or exception message) risks Prometheus/memory exhaustion; "
                    "keep high-cardinality values on traces (`highCardinalityKeyValue`) or logs",
                )
            )
    return out


def scan_non_static_testcontainers(code: str, *, is_kt: bool) -> list[tuple[int, str, str]]:
    """Warn when @Container under @Testcontainers is non-static (recreates container per test)."""
    if not TESTCONTAINERS_ANNO_RE.search(code):
        return []
    out: list[tuple[int, str, str]] = []
    if is_kt:
        companion_spans: list[tuple[int, int]] = []
        for cm in COMPANION_OBJECT_RE.finditer(code):
            span = _extract_brace_block(code, cm.end() - 1)
            if span is not None:
                companion_spans.append(span)
        for m in CONTAINER_ANNO_RE.finditer(code):
            in_companion = any(s <= m.start() <= e for s, e in companion_spans)
            if not in_companion:
                lineno = code.count("\n", 0, m.start()) + 1
                out.append(
                    (
                        lineno,
                        "non-static-testcontainer",
                        "`@Container` outside `companion object` restarts the container for every test; share it inside `companion object`",
                    )
                )
        return out

    lines = code.splitlines()
    for i, raw in enumerate(lines):
        if not CONTAINER_ANNO_RE.search(raw):
            continue
        target_line = _annotated_declaration(lines, i)
        if target_line is None:
            continue
        t_idx, t_decl = target_line
        if not re.search(r"\bstatic\b", t_decl):
            out.append(
                (
                    t_idx + 1,
                    "non-static-testcontainer",
                    "non-`static` `@Container` restarts the container for every test method; make the container `static`",
                )
            )
    return out


def _strip_sql_comments(sql: str) -> str:
    no_block = re.sub(r"/\*.*?\*/", lambda m: _blank_non_newlines(m.group(0)), sql, flags=re.DOTALL)
    return re.sub(r"--[^\n]*", lambda m: " " * len(m.group(0)), no_block)


def _check_sql_ddl_safety(
    root_path: Path,
    changed: dict[str, tuple[str, str]],
    untracked: set[str],
    target_set: set[str] | None,
    staged: bool = False,
) -> list[str]:
    """Warn on lock-unsafe DDL in newly added Flyway V<n>__*.sql migrations on pre-existing tables."""
    warnings: list[str] = []
    added_sql: list[str] = []
    for p in sorted(untracked):
        if target_set is not None and p not in target_set:
            continue
        if p.lower().endswith(".sql") and FLYWAY_VERSIONED_RE.match(Path(p).name):
            added_sql.append(p)
    for cur_path, (status, _bp) in sorted(changed.items()):
        if target_set is not None and cur_path not in target_set:
            continue
        if status.startswith("A") and cur_path.lower().endswith(".sql") and FLYWAY_VERSIONED_RE.match(Path(cur_path).name):
            added_sql.append(cur_path)

    for rel in added_sql:
        if staged:
            raw = read_index_text(rel)
            if raw is None:
                continue
        else:
            full = root_path / rel
            if not full.is_file():
                continue
            raw = full.read_text(encoding="utf-8", errors="replace")
        sql = _strip_sql_comments(raw)
        created_tables = {m.group(1).strip('"`').lower() for m in SQL_CREATE_TABLE_RE.finditer(sql)}
        has_not_valid = bool(re.search(r"\bNOT\s+VALID\b|\bVALIDATE\s+CONSTRAINT\b", sql, re.IGNORECASE))

        for m in SQL_CREATE_INDEX_UNSAFE_RE.finditer(sql):
            tbl = m.group(1).strip('"`').lower()
            if tbl in created_tables:
                continue
            lineno = sql.count("\n", 0, m.start()) + 1
            warnings.append(
                f"{rel}:{lineno}: WARNING [lock-unsafe-ddl]: `CREATE INDEX` on existing table `{tbl}` without `CONCURRENTLY` "
                "takes a write-blocking lock on Postgres; use `CREATE INDEX CONCURRENTLY` in a non-transactional migration"
            )
        if not has_not_valid:
            for m in SQL_SET_NOT_NULL_RE.finditer(sql):
                tbl = m.group(1).strip('"`').lower()
                if tbl in created_tables:
                    continue
                lineno = sql.count("\n", 0, m.start()) + 1
                warnings.append(
                    f"{rel}:{lineno}: WARNING [lock-unsafe-ddl]: `SET NOT NULL` on existing table `{tbl}` scans under `ACCESS EXCLUSIVE` "
                    "on Postgres; prefer `CHECK (... IS NOT NULL) NOT VALID` + `VALIDATE CONSTRAINT`"
                )
    return warnings


def is_src_main_path(rel_path: str) -> bool:
    parts = Path(rel_path).parts
    return any(parts[i] == "src" and parts[i + 1] == "main" for i in range(len(parts) - 1))


def _strip_import_lines(code: str) -> str:
    out = [
        re.sub(r"[^\n]", " ", ln) if re.match(r"\s*(?:package|import)\b", ln) else ln
        for ln in code.splitlines()
    ]
    return "\n".join(out)


def _is_subclass_head(head: str, body: str) -> bool:
    if re.search(r"\bextends\b", head):
        return True
    # Kotlin inheritance uses a top-level ':' outside constructor params/generics. Only a superclass is
    # constructed (`: Base(...)` or `super(...)` in the body); `: Serializable` cannot provide the @Id.
    colon = _top_level_colon(head)
    return colon >= 0 and ("(" in head[colon:] or bool(re.search(r"\bsuper\s*\(", body)))


def _class_member_span(code: str, decl_offset: int) -> tuple[int, int]:
    """Return the span of a class header + body (or its constructor params when bodyless)."""
    n = len(code)
    pos = decl_offset
    paren_depth = 0
    while pos < n:
        ch = code[pos]
        if ch == "(":
            paren_depth += 1
        elif ch == ")":
            paren_depth = max(0, paren_depth - 1)
        elif ch == "{" and paren_depth == 0:
            span = _extract_brace_block(code, pos)
            return decl_offset, (span[1] if span is not None else pos)
        elif ch == ";" and paren_depth == 0:
            return decl_offset, pos + 1
        elif ch == "\n" and paren_depth == 0:
            look = pos + 1
            while look < n and code[look] in " \t\r\n":
                look += 1
            if look >= n:
                return decl_offset, pos
            nxt = code[look]
            if nxt == "{":
                span = _extract_brace_block(code, look)
                return decl_offset, (span[1] if span is not None else look)
            line_end = code.find("\n", look)
            decl = strip_leading_annotations(code[look : line_end if line_end != -1 else n])
            if CONSTRUCTOR_LINE_RE.match(decl):
                # Kotlin primary constructor on the line after the class name.
                pos = look + 1
                continue
            if nxt == "@" or nxt == "}" or NEW_DECL_LINE_RE.match(code, look):
                return decl_offset, pos
        pos += 1
    return decl_offset, n


def scan_entity_missing_id(code: str) -> list[tuple[int, str, str]]:
    """Flag @Entity classes without @Id/@EmbeddedId; exempt @MappedSuperclass and subclasses."""
    lines = code.splitlines()
    offsets = _line_start_offsets(code)
    out: list[tuple[int, str, str]] = []
    foreign_import = bool(FOREIGN_ENTITY_IMPORT_RE.search(code))
    id_aliases = [re.compile(rf"@(?:\w+:)?{re.escape(name)}\b") for name in JPA_ID_ALIAS_IMPORT_RE.findall(code)]
    for i, raw in enumerate(lines):
        anno = ENTITY_ANNO_RE.search(raw)
        if not anno:
            continue
        # jMolecules and similar libraries also ship an `@Entity` that is not a JPA mapping.
        if "persistence" not in anno.group(0) if "." in anno.group(0) else foreign_import:
            continue
        target = _annotated_declaration(lines, i)
        if target is None:
            continue
        t_idx, t_decl = target
        if not CLASS_DECL_RE.search(t_decl):
            continue
        annotation_block = "\n".join(lines[i : t_idx + 1])
        if MAPPED_SUPERCLASS_ANNO_RE.search(annotation_block):
            continue
        decl_offset = offsets[t_idx] if t_idx < len(offsets) else len(code)
        start, end = _class_member_span(code, decl_offset)
        brace = code.find("{", start, end)
        head = code[start:brace] if brace != -1 else code[start:end]
        members = code[start:end]
        if _is_subclass_head(head, members):
            continue
        if any(p.search(members) for p in (JPA_ID_ANNO_RE, JPA_ID_BRACKET_RE, *id_aliases)):
            continue
        out.append(
            (
                i + 1,
                "entity-missing-id",
                "`@Entity` class has no `@Id`/`@EmbeddedId` identifier; JPA requires a primary key mapping",
            )
        )
    return out


def _wires_external_validator(code: str) -> bool:
    """True when a wired validator is defined outside this file, so its `aud` check cannot be judged here."""
    pending: list[str] = []
    for match in JWT_VALIDATOR_WIRING_RE.finditer(code):
        if match.group(0).endswith("("):
            close = _find_closing_paren(code, match.end() - 1)
            pending.append(code[match.end() : close if close is not None else len(code)])
        else:
            pending.append(re.split(r"[;\n]", code[match.end() :], maxsplit=1)[0])
    seen: set[str] = set()
    while pending:
        expr = STRING_LITERAL_RE.sub("", JWT_NON_AUDIENCE_CALL_RE.sub("", pending.pop()))
        for name in re.findall(r"(?<![\w.])[A-Za-z_]\w*", expr):
            if name in seen or name in JWT_VALIDATOR_BUILTINS:
                continue
            seen.add(name)
            assigned = re.findall(rf"\b{name}\b\s*(?::[^=\n]*)?=(?!=)\s*([^;\n]+)", code)
            pending.extend(assigned)
            if not assigned and not re.search(rf"\bclass\s+{name}\b", code):
                return True
    return False


def _jwt_audience_validation(code: str) -> str:
    """Classify the wired validator as 'ok' (aud visible), 'external' (defined elsewhere) or 'missing'."""
    if not JWT_VALIDATOR_WIRING_RE.search(code):
        return "missing"
    if JWT_CLAIM_VALIDATOR_AUD_RE.search(code):
        return "ok"
    if _wires_external_validator(code):
        return "external"
    if not JWT_AUD_TOKEN_RE.search(code):
        return "missing"
    if DELEGATING_VALIDATOR_RE.search(code):
        return "ok"
    if OAUTH2_VALIDATOR_RE.search(code):
        return "ok"
    if OAUTH2_VALIDATOR_IMPL_RE.search(code):
        return "ok"
    return "missing"


def scan_jwt_missing_audience_validator(code_no_strings: str, cleaned: str) -> list[tuple[int, str, str]]:
    """Flag NimbusJwtDecoder/JwtDecoders built without a visible audience-validating OAuth2TokenValidator."""
    if not JWT_DECODER_RE.search(code_no_strings):
        return []
    status = _jwt_audience_validation(_strip_import_lines(cleaned))
    if status == "ok":
        return []
    if status == "external":
        rule = "jwt-audience-validator-unverified"
        message = (
            "the wired JWT validator is defined outside this file; confirm that it checks `aud`"
        )
    else:
        rule = "jwt-missing-audience-validator"
        message = (
            "`NimbusJwtDecoder` is created without an audience-validating validator; wire "
            "`setJwtValidator(...)` with `JwtClaimValidator(\"aud\", ...)` or an `OAuth2TokenValidator` that checks `aud`"
        )
    out: list[tuple[int, str, str]] = []
    for match in JWT_DECODER_RE.finditer(code_no_strings):
        lineno = code_no_strings.count("\n", 0, match.start()) + 1
        out.append((lineno, rule, message))
    return out


def scan_empty_catch_blocks(code_no_strings: str, raw: str) -> list[tuple[int, str, str]]:
    """Flag strictly empty catch blocks; a comment-only body counts as explicitly handled."""
    out: list[tuple[int, str, str]] = []
    for match in CATCH_KEYWORD_RE.finditer(code_no_strings):
        open_paren = match.end() - 1
        close_paren = _find_closing_paren(code_no_strings, open_paren)
        if close_paren is None:
            continue
        pos = close_paren + 1
        while pos < len(code_no_strings) and code_no_strings[pos].isspace():
            pos += 1
        if pos >= len(code_no_strings) or code_no_strings[pos] != "{":
            continue
        span = _extract_brace_block(code_no_strings, pos)
        if span is None:
            continue
        b_start, b_end = span
        # Raw text, so a comment or a literal fallback value (`catch (e: X) { "" }`) counts as handled.
        if raw[b_start + 1 : b_end - 1].strip():
            continue
        lineno = code_no_strings.count("\n", 0, match.start()) + 1
        out.append(
            (
                lineno,
                "empty-catch-block",
                "empty catch block silently swallows exceptions; handle, log, or rethrow",
            )
        )
    return out


def scan_raw_thread_or_unbounded_executor(code: str, is_kt: bool = False) -> list[tuple[int, str, str]]:
    """Warn on raw Thread/ExecutorService creation in production code."""
    out: list[tuple[int, str, str]] = []
    seen: set[int] = set()
    patterns = [RAW_THREAD_RE, UNBOUNDED_EXECUTOR_RE]
    if is_kt:
        patterns.append(KOTLIN_THREAD_LAMBDA_RE)
        if KOTLIN_THREAD_BUILDER_IMPORT_RE.search(code):
            patterns.append(KOTLIN_THREAD_BUILDER_RE)
    for pattern in patterns:
        for match in pattern.finditer(code):
            # `fun worker(): Thread {` is a return type followed by the function body.
            if pattern is KOTLIN_THREAD_LAMBDA_RE and code[: match.start()].rstrip().endswith(":"):
                continue
            if match.start() in seen:
                continue
            seen.add(match.start())
            lineno = code.count("\n", 0, match.start()) + 1
            out.append((lineno, "raw-thread-or-unbounded-executor", RAW_THREAD_MSG))
    return out


def scan_jvm_file(
    rel_path: str,
    content: str,
    boot_major: int | None = None,
    *,
    extra_domain_packages: list[str] | None = None,
    helm_multi_replica: bool = False,
    kotlin_plugins: tuple[bool, bool, bool] = (False, True, True),
) -> list[tuple[int, str, str]]:
    """Return list of (1-based line, rule_id, message) findings for a Java/Kotlin file."""
    ext = Path(rel_path).suffix
    is_kt = ext in {".kt", ".kts"}
    cleaned = strip_comments(content, is_kt=is_kt)
    code_no_strings = strip_comments_and_strings(content, is_kt=is_kt)
    lines = code_no_strings.splitlines()
    paren_depths = _paren_depth_at_line_starts(code_no_strings)
    test_file = is_test_path(rel_path)
    domain_file = is_domain_path(rel_path, extra_domain_packages)
    out: list[tuple[int, str, str]] = []

    has_kt_build, has_allopen, has_jpa = kotlin_plugins

    for i, raw in enumerate(lines):
        lineno = i + 1
        line_paren_depth = paren_depths[i] if i < len(paren_depths) else 0

        # 1. @Transactional on private method
        if TRANSACTIONAL_RE.search(raw):
            target_line = _annotated_declaration(lines, i)
            if target_line is not None:
                t_idx, t_decl = target_line
                if is_kt and KOTLIN_PRIVATE_FUN_RE.search(t_decl):
                    out.append((t_idx + 1, "transactional-on-private", "@Transactional on private Kotlin method"))
                elif not is_kt and JAVA_PRIVATE_METHOD_RE.search(t_decl):
                    out.append((t_idx + 1, "transactional-on-private", "@Transactional on private Java method"))

        # 2. @Entity on Kotlin data class + missing kotlin-jpa plugin
        if is_kt and ENTITY_RE.search(raw):
            target_line = _annotated_declaration(lines, i)
            if target_line is not None:
                t_idx, t_decl = target_line
                if KOTLIN_DATA_CLASS_RE.search(t_decl):
                    out.append((t_idx + 1, "entity-data-class", "@Entity on Kotlin data class breaks JPA proxy/equality"))
            if has_kt_build and not has_jpa and not test_file:
                cls_idx = target_line[0] if target_line is not None else i
                if not _kotlin_entity_has_noarg_ctor(lines, cls_idx):
                    out.append(
                        (lineno, "kotlin-missing-jpa", "@Entity in Kotlin without kotlin-jpa/noarg plugin (JPA requires a no-arg constructor)")
                    )

        # 18a. Missing kotlin-spring / allopen plugin on proxied Kotlin class
        if is_kt and not test_file and has_kt_build and not has_allopen and ALLOPEN_ANNO_RE.search(raw):
            target_line = _annotated_declaration(lines, i)
            if target_line is not None:
                t_idx, t_decl = target_line
                if re.search(r"\bclass\b", t_decl) and not re.search(r"\b(?:open|abstract)\b", t_decl):
                    out.append(
                        (
                            t_idx + 1,
                            "kotlin-missing-allopen",
                            "Spring proxy annotation on final Kotlin class without kotlin-spring/allopen plugin",
                        )
                    )

        # 3. ..domain.. importing frameworks or its own adapters/infrastructure
        if domain_file:
            m = DOMAIN_FORBIDDEN_IMPORT_RE.match(raw)
            if m:
                out.append((lineno, "domain-framework-import", f"domain package imports forbidden framework `{m.group(1)}*`"))
            else:
                cm = DOMAIN_CROSS_LAYER_IMPORT_RE.match(raw)
                if cm:
                    out.append(
                        (
                            lineno,
                            "domain-framework-import",
                            f"domain package imports cross-layer `{cm.group('path')}` "
                            "(the domain owns its ports; adapters and infrastructure depend inwards)",
                        )
                    )

        # 4. Field injection (@Autowired / @Inject on field) in production code
        if not test_file and AUTOWIRED_RE.search(raw):
            if FIELD_ANNOTATION_RE.search(raw):
                out.append((lineno, "field-injection", "field injection via @field:Autowired/@field:Inject"))
            elif line_paren_depth > 0:
                out.append(
                    (
                        lineno,
                        "redundant-constructor-autowired",
                        "@Autowired on constructor parameter is redundant in Spring; rely on single-constructor injection",
                    )
                )
            else:
                target_line = _annotated_declaration(lines, i)
                if target_line is not None:
                    t_idx, t_decl = target_line
                    if is_kt:
                        if KOTLIN_FIELD_RE.search(t_decl) and not KOTLIN_NON_FIELD_RE.search(t_decl):
                            out.append((t_idx + 1, "field-injection", "field injection on Kotlin property/lateinit var"))
                    else:
                        head = re.split(r"[;=]", t_decl, maxsplit=1)[0]
                        if "(" not in head and "class " not in head and "interface " not in head:
                            out.append((t_idx + 1, "field-injection", "field injection via @Autowired/@Inject on Java field"))

        # 7-9. Spring Boot 3+ / 4+ version-skew checks
        if boot_major is not None and boot_major >= 3:
            jm = JAVAX_BOOT3_IMPORT_RE.match(raw)
            if jm:
                out.append(
                    (
                        lineno,
                        "javax-on-boot3+",
                        f"legacy `{jm.group(1)}*` import on Spring Boot {boot_major}+ (use `jakarta.*`)",
                    )
                )
            if REMOVED_SECURITY_ADAPTER_RE.search(raw):
                out.append(
                    (
                        lineno,
                        "removed-security-adapter",
                        "`WebSecurityConfigurerAdapter` was removed in Spring Boot 3+ (declare a `SecurityFilterChain` bean)",
                    )
                )
            if test_file and JUNIT4_IMPORT_RE.match(raw):
                out.append(
                    (
                        lineno,
                        "junit4-on-boot3+",
                        f"JUnit 4 import on Spring Boot {boot_major}+ (use JUnit 5 `org.junit.jupiter.api.Test`)",
                    )
                )

    # 6. Mock-only test & Testcontainers hygiene
    if test_file:
        out.extend(scan_mock_only_tests(code_no_strings))
        out.extend(scan_non_static_testcontainers(code_no_strings, is_kt=is_kt))

    # 10-12 & 23. Kotlin coroutine invariants (production code)
    if is_kt and not test_file:
        out.extend(scan_kotlin_coroutines(content))

    # 13-17 & 24-33. Production code mechanical checks (Java + Kotlin)
    if not test_file and ext in {".java", ".kt"}:
        out.extend(scan_bigdecimal_float_ctor(code_no_strings))
        out.extend(scan_self_invocation(code_no_strings, is_kt=is_kt))
        out.extend(scan_request_validation(code_no_strings))
        out.extend(scan_unsafe_deserialization(code_no_strings))
        out.extend(scan_network_io_in_transaction(code_no_strings, is_kt=is_kt))
        out.extend(scan_jpa_implicit_eager(code_no_strings))
        out.extend(scan_exception_message_in_handler(code_no_strings, is_kt=is_kt))
        out.extend(scan_high_cardinality_metric_tags(cleaned))
        if RESILIENCE4J_USAGE_RE.search(code_no_strings) and SPRING_RETRY_USAGE_RE.search(code_no_strings):
            m = RESILIENCE4J_USAGE_RE.search(code_no_strings)
            if m is not None:
                lineno = code_no_strings.count("\n", 0, m.start()) + 1
                out.append(
                    (
                        lineno,
                        "mixed-resilience-stack",
                        "Resilience4j and Spring Retry/@EnableResilientMethods are mixed in the same file; "
                        "standardize on Resilience4j and remove the Spring retry stack from the call path",
                    )
                )
        seen_resttemplate_lines: set[int] = set()
        for m in RESTTEMPLATE_USAGE_RE.finditer(code_no_strings):
            lineno = code_no_strings.count("\n", 0, m.start()) + 1
            if lineno in seen_resttemplate_lines:
                continue
            seen_resttemplate_lines.add(lineno)
            out.append(
                (
                    lineno,
                    "resttemplate-usage",
                    "RestTemplate is in maintenance mode; use RestClient or a declarative @HttpExchange interface instead",
                )
            )
        for m in PERMIT_ALL_DEFAULT_RE.finditer(code_no_strings):
            lineno = code_no_strings.count("\n", 0, m.start()) + 1
            out.append(
                (
                    lineno,
                    "permit-all-default",
                    "`anyRequest().permitAll()`/`anonymous()` (or the anyExchange equivalent) disables "
                    "deny-by-default; require authentication/authorization or denyAll for unmatched paths",
                )
            )
        out.extend(scan_wildcard_permit_all(code_no_strings, cleaned))
        out.extend(scan_unbounded_findall(code_no_strings))
        for m in EAGER_COLLECTION_RE.finditer(code_no_strings):
            lineno = code_no_strings.count("\n", 0, m.start()) + 1
            out.append(
                (
                    lineno,
                    "jpa-eager-collection",
                    "FetchType.EAGER on @OneToMany/@ManyToMany causes N+1/cartesian explosions; use LAZY + fetch joins/EntityGraph",
                )
            )
        if not HTTP_TIMEOUT_HINT_RE.search(code_no_strings):
            for m in HTTP_CLIENT_BUILD_RE.finditer(code_no_strings):
                lineno = code_no_strings.count("\n", 0, m.start()) + 1
                out.append(
                    (
                        lineno,
                        "http-client-no-timeout",
                        "HTTP client created without explicit connect/read timeouts; configure bounded timeouts on the request factory/connector",
                    )
                )
        if helm_multi_replica and SCHEDULED_RE.search(code_no_strings) and not SHEDLOCK_OR_DBSCHED_RE.search(code_no_strings):
            for m in SCHEDULED_RE.finditer(code_no_strings):
                lineno = code_no_strings.count("\n", 0, m.start()) + 1
                out.append(
                    (
                        lineno,
                        "scheduled-without-lock",
                        "@Scheduled runs on every replica (Helm replicaCount > 1); guard with @SchedulerLock (ShedLock) or db-scheduler",
                    )
                )

    # 26-28 & 36. src/main entity, JWT audience, empty-catch, and thread-pool checks.
    if not test_file and ext in {".java", ".kt"} and is_src_main_path(rel_path):
        out.extend(scan_entity_missing_id(code_no_strings))
        out.extend(scan_jwt_missing_audience_validator(code_no_strings, cleaned))
        out.extend(scan_empty_catch_blocks(code_no_strings, content))
        out.extend(scan_raw_thread_or_unbounded_executor(code_no_strings, is_kt=is_kt))

    if domain_file:
        out.extend(scan_domain_time_source(code_no_strings))

    # 19. Blocking sleep is a BLOCKER in every JVM source set (production and tests).
    sleep_message = (
        "blocking sleep in test code; use Awaitility at external async boundaries "
        "(Kafka consumers, outbox pollers, Testcontainers) with a bounded timeout, or "
        "kotlinx-coroutines-test runTest/virtual time for coroutines"
        if test_file
        else "blocking sleep in production code; use a scheduler, bounded backoff, or event wait instead"
    )
    for pattern in (THREAD_SLEEP_RE, TIME_UNIT_SLEEP_RE, LOCK_SUPPORT_PARK_RE):
        for match in pattern.finditer(code_no_strings):
            lineno = code_no_strings.count("\n", 0, match.start()) + 1
            out.append((lineno, "blocking-sleep", sleep_message))
    alias_calls = [rf"{name}\s*\.\s*sleep" for name in THREAD_ALIAS_IMPORT_RE.findall(code_no_strings)]
    alias_calls += THREAD_SLEEP_ALIAS_IMPORT_RE.findall(code_no_strings)
    for call in alias_calls:
        alias_call = re.compile(rf"(?<![\w.]){call}\s*\(")
        for match in alias_call.finditer(code_no_strings):
            lineno = code_no_strings.count("\n", 0, match.start()) + 1
            out.append((lineno, "blocking-sleep", sleep_message))
    if TIME_UNIT_STATIC_IMPORT_RE.search(code_no_strings):
        for match in TIME_UNIT_BARE_SLEEP_RE.finditer(code_no_strings):
            lineno = code_no_strings.count("\n", 0, match.start()) + 1
            out.append((lineno, "blocking-sleep", sleep_message))
    if THREAD_SLEEP_STATIC_IMPORT_RE.search(code_no_strings):
        for match in BARE_SLEEP_CALL_RE.finditer(code_no_strings):
            line_start = code_no_strings.rfind("\n", 0, match.start()) + 1
            line_prefix = code_no_strings[line_start : match.start()]
            if re.search(r"\b(?:fun|void)\s+$", line_prefix):
                continue
            lineno = code_no_strings.count("\n", 0, match.start()) + 1
            out.append((lineno, "blocking-sleep", sleep_message))

    # 20. Fast Spring test-loop hygiene warning, restricted to conventional src/test/ sources.
    if is_src_test_path(rel_path):
        for match in DIRTIES_CONTEXT_RE.finditer(code_no_strings):
            lineno = code_no_strings.count("\n", 0, match.start()) + 1
            out.append(
                (
                    lineno,
                    "dirties-context-in-test",
                    "@DirtiesContext destroys the Spring TestContext cache; isolate the stateful test or fix the state leak",
                )
            )

    return out


def changed_files(base: str) -> tuple[dict[str, tuple[str, str]], set[str]]:
    """Return ({current_path: (status, base_path)}, untracked_paths), including deletions (`D`)."""
    fields = git("-c", "diff.renameLimit=10000", "diff", "-z", "--name-status", "-M30%", base).split("\0")
    changed: dict[str, tuple[str, str]] = {}
    i = 0
    while i < len(fields) - 1:
        status = fields[i]
        if status.startswith(("R", "C")):
            old_path, new_path = fields[i + 1], fields[i + 2]
            changed[new_path] = (status, old_path)
            i += 3
        else:
            path = fields[i + 1]
            changed[path] = (status, path)
            i += 2
    untracked = {
        f for f in git("ls-files", "-z", "--others", "--exclude-standard").split("\0") if f
    }
    return changed, untracked


def read_at_base(base: str, path: str) -> str | None:
    r = run_git("show", f"{base}:{path}")
    return r.stdout if r.returncode == 0 else None


def _has_head() -> bool:
    r = run_git("rev-parse", "--verify", "HEAD^{commit}")
    return r.returncode == 0


def staged_changed_files() -> dict[str, tuple[str, str]]:
    """Staged files mapping {current_path: (status, base_path)} read from the index, including deletions (`D`)."""
    fields = git(
        "-c", "diff.renameLimit=10000", "diff", "--cached", "-z", "--name-status", "-M30%", "--diff-filter=ACDMR"
    ).split("\0")
    changed: dict[str, tuple[str, str]] = {}
    i = 0
    while i < len(fields) - 1:
        status = fields[i]
        if status.startswith(("R", "C")):
            old_path, new_path = fields[i + 1], fields[i + 2]
            changed[new_path] = (status, old_path)
            i += 3
        else:
            path = fields[i + 1]
            changed[path] = (status, path)
            i += 2
    return changed


def read_index_text(path: str) -> str | None:
    r = run_git("show", f":{path}")
    return r.stdout if r.returncode == 0 else None


def _index_dir_names(dir_rel: str) -> list[str]:
    r = run_git("ls-files", "-z", "--", dir_rel or ".")
    if r.returncode != 0:
        return []
    parent = dir_rel or "."
    return [
        Path(f).name
        for f in r.stdout.split("\0")
        if f and Path(f).parent.as_posix() == parent
    ]


def _base_stack_files(base: str, pattern: re.Pattern[str], grep_pattern: str) -> set[str]:
    """Return production JVM files at `base` that reference the given resilience package."""
    r = run_git("grep", "-l", "-E", grep_pattern, base, "--", "*.java", "*.kt")
    if r.returncode not in (0, 1):
        return set()
    files: set[str] = set()
    for line in r.stdout.splitlines():
        _ref, sep, path = line.partition(":")
        if not sep or Path(path).suffix not in {".java", ".kt"} or is_test_path(path):
            continue
        content = read_at_base(base, path)
        if content is None:
            continue
        code = strip_comments_and_strings(content, is_kt=path.endswith(".kt"))
        if pattern.search(code):
            files.add(path)
    return files


def _current_stack_files(
    pattern: re.Pattern[str],
    grep_pattern: str,
    untracked: set[str],
    staged: bool = False,
) -> set[str]:
    """Return current production JVM files that reference the given resilience package."""
    if staged:
        r = run_git("grep", "--cached", "-l", "-E", grep_pattern, "--", "*.java", "*.kt")
        paths = set(r.stdout.splitlines()) if r.returncode in (0, 1) else set()
    else:
        r = run_git("grep", "-l", "-E", grep_pattern, "--", "*.java", "*.kt")
        paths = set(r.stdout.splitlines()) if r.returncode in (0, 1) else set()
        paths.update(p for p in untracked if Path(p).suffix in {".java", ".kt"})
    files: set[str] = set()
    for path in paths:
        if Path(path).suffix not in {".java", ".kt"} or is_test_path(path):
            continue
        if staged:
            content = read_index_text(path)
            if content is None:
                continue
        else:
            try:
                content = Path(path).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
        if pattern.search(strip_comments_and_strings(content, is_kt=path.endswith(".kt"))):
            files.add(path)
    return files


def _base_migration_versions(base: str) -> dict[str, set[tuple[int, ...]]]:
    """Return {migration_dir: {version_tuple, ...}} for all V<n>__ files at `base`."""
    r = run_git("ls-tree", "-r", "--name-only", base)
    by_dir: dict[str, set[tuple[int, ...]]] = collections.defaultdict(set)
    if r.returncode != 0:
        return by_dir
    for rel in r.stdout.splitlines():
        p = Path(rel)
        m = FLYWAY_VERSIONED_RE.match(p.name)
        if m:
            by_dir[p.parent.as_posix()].add(version_tuple(m.group(1)))
    return by_dir


def _check_flyway_hygiene(
    base: str,
    root_path: Path,
    changed: dict[str, tuple[str, str]],
    untracked: set[str],
    target_set: set[str] | None,
    staged: bool = False,
) -> list[str]:
    """Check edited/deleted/duplicate/out-of-order Flyway & Liquibase migrations."""
    blockers: list[str] = []
    base_versions = _base_migration_versions(base)

    # 1. Modified, non-R100 renamed, or deleted existing immutable migrations
    for cur_path, (status, base_path) in sorted(changed.items()):
        if target_set is not None and cur_path not in target_set:
            continue
        if status == "D":
            if is_immutable_migration(base_path) and read_at_base(base, base_path) is not None:
                blockers.append(
                    f"{base_path}:1: BLOCKER [deleted-migration]: applied migration `{base_path}` was deleted; add a new forward migration instead"
                )
            continue
        if status == "R100":
            # Pure move with 100% identical content
            continue
        if status.startswith(("M", "R")) and (is_immutable_migration(base_path) or is_immutable_migration(cur_path)):
            if read_at_base(base, base_path) is not None:
                blockers.append(
                    f"{cur_path}:1: BLOCKER [edited-migration]: existing migration `{base_path}` was modified; add a new migration instead"
                )

    # 2. Newly added V<n>__ migrations: check duplicates & out-of-order (< max base version)
    added_v_files: list[str] = []
    for p in sorted(untracked):
        if target_set is not None and p not in target_set:
            continue
        if FLYWAY_VERSIONED_RE.match(Path(p).name):
            added_v_files.append(p)
    for cur_path, (status, _bp) in sorted(changed.items()):
        if target_set is not None and cur_path not in target_set:
            continue
        if status.startswith("A") and FLYWAY_VERSIONED_RE.match(Path(cur_path).name):
            added_v_files.append(cur_path)

    for rel in added_v_files:
        p = Path(rel)
        m = FLYWAY_VERSIONED_RE.match(p.name)
        if not m:
            continue
        ver_str = m.group(1)
        ver_t = version_tuple(ver_str)
        mig_dir_key = p.parent.as_posix()
        mig_dir_abs = root_path / p.parent

        # Duplicate version number in same migration directory
        same_ver = []
        if staged:
            for name in sorted(_index_dir_names(mig_dir_key)):
                sm = FLYWAY_VERSIONED_RE.match(name)
                if sm and version_tuple(sm.group(1)) == ver_t:
                    same_ver.append(name)
        elif mig_dir_abs.is_dir():
            for sib in sorted(mig_dir_abs.iterdir()):
                if not sib.is_file():
                    continue
                sm = FLYWAY_VERSIONED_RE.match(sib.name)
                if sm and version_tuple(sm.group(1)) == ver_t:
                    same_ver.append(sib.name)
        if len(same_ver) > 1:
            blockers.append(
                f"{rel}:1: BLOCKER [duplicate-migration-version]: duplicate Flyway version V{ver_str} ({', '.join(same_ver)})"
            )
            continue

        # Out-of-order: new version strictly less than highest version already present at base
        existing_vers = base_versions.get(mig_dir_key)
        if existing_vers:
            max_base = max(existing_vers)
            if ver_t < max_base:
                max_str = ".".join(str(x) for x in max_base)
                blockers.append(
                    f"{rel}:1: BLOCKER [out-of-order-migration]: new migration V{ver_str} is older than highest base migration V{max_str}"
                )

    return blockers


def _fresh_finding_lines(
    current_lines: list[int],
    current_text: str,
    base_lines: list[int],
    base_text: str | None,
    fresh: int,
) -> list[int]:
    """Pick the most likely newly introduced finding lines while preserving multiset suppression."""
    current_source = current_text.splitlines()
    base_source = base_text.splitlines() if base_text is not None else []

    def source_line(source: list[str], lineno: int) -> str:
        if 1 <= lineno <= len(source):
            return source[lineno - 1].strip()
        return ""

    remaining_base = collections.Counter(source_line(base_source, line) for line in base_lines)
    chosen: list[int] = []
    for lineno in sorted(current_lines):
        text = source_line(current_source, lineno)
        if remaining_base[text] > 0:
            remaining_base[text] -= 1
        else:
            chosen.append(lineno)

    if len(chosen) < fresh:
        chosen_set = set(chosen)
        remaining = [line for line in sorted(current_lines) if line not in chosen_set]
        base_line_numbers = set(base_lines)
        for lineno in remaining:
            if lineno not in base_line_numbers:
                chosen.append(lineno)
                if len(chosen) >= fresh:
                    break
        if len(chosen) < fresh:
            for lineno in remaining:
                if lineno not in chosen:
                    chosen.append(lineno)
                    if len(chosen) >= fresh:
                        break
    return sorted(chosen[:fresh])


def _normalize_target_file(raw: str, root: Path, base_cwd: Path | None = None) -> str:
    p = Path(raw)
    if not p.is_absolute():
        p = ((base_cwd or Path.cwd()) / p).resolve()
    else:
        p = p.resolve()
    try:
        return p.relative_to(root).as_posix()
    except ValueError:
        return str(p)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default=None, help="Git ref to diff against (e.g. main, HEAD, merge-base)")
    ap.add_argument("--staged", action="store_true", help="Diff staged index blobs against HEAD (ignores unstaged WIP)")
    ap.add_argument("--file", action="append", default=[], help="Specific file(s) to check (instead of all changed files)")
    ap.add_argument("--boot-version", default=None, help="Override detected Spring Boot version (e.g. 3.4.2)")
    args = ap.parse_args()

    if not args.base and not args.file and not args.staged:
        ap.error("one of --base, --file, or --staged is required")
    if args.base and args.staged:
        ap.error("--staged always compares against HEAD and cannot be combined with --base")

    staged = args.staged
    orig_cwd = Path.cwd().resolve()
    changed: dict[str, tuple[str, str]] = {}
    untracked: set[str] = set()
    try:
        if staged:
            root = git("rev-parse", "--show-toplevel").strip()
            os.chdir(root)
            changed = staged_changed_files()
            untracked = set()
            args.base = "HEAD" if _has_head() else None
        elif args.base:
            root = git("rev-parse", "--show-toplevel").strip()
            os.chdir(root)
            changed, untracked = changed_files(args.base)
        else:
            r = run_git("rev-parse", "--show-toplevel")
            root = r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else str(orig_cwd)
            os.chdir(root)
    except subprocess.CalledProcessError as exc:
        print(f"ERROR: {exc.stderr.strip() or exc}", file=sys.stderr)
        return 2

    root_path = Path(root).resolve()
    extra_domain_packages = _load_agents_domain_packages(root_path, staged=staged)
    helm_multi_replica = _detect_helm_multi_replica(root_path, staged=staged)

    blocker_report: list[str] = []
    warning_report: list[str] = []

    if args.file:
        target_files = [_normalize_target_file(f, root_path, orig_cwd) for f in args.file]
        target_set = set(target_files)
        if args.base:
            blocker_report.extend(_check_flyway_hygiene(args.base, root_path, changed, untracked, target_set, staged=staged))
            warning_report.extend(_check_sql_ddl_safety(root_path, changed, untracked, target_set, staged=staged))
        all_jvm = sorted(
            p
            for p in target_set
            if Path(p).suffix in JVM_EXTS
            and (read_index_text(p) is not None if staged else os.path.isfile(p))
        )
    else:
        if args.base:
            blocker_report.extend(_check_flyway_hygiene(args.base, root_path, changed, untracked, None, staged=staged))
            warning_report.extend(_check_sql_ddl_safety(root_path, changed, untracked, None, staged=staged))
        if staged:
            all_jvm = sorted(p for p, (status, _bp) in changed.items() if status != "D" and Path(p).suffix in JVM_EXTS)
        else:
            all_jvm = sorted(
                p
                for p in (set(changed) | untracked)
                if Path(p).suffix in JVM_EXTS and os.path.isfile(p)
            )

    kotlin_plugins = _detect_kotlin_compiler_plugins(root_path, target_files=all_jvm or None, staged=staged)
    boot_major = detect_spring_boot_major(root_path, args.boot_version, target_files=all_jvm or None, staged=staged)

    current_resilience4j: dict[str, int] = {}
    current_spring_retry: dict[str, int] = {}

    for cur_path in all_jvm:
        if staged:
            cur_text = read_index_text(cur_path)
            if cur_text is None:
                continue
        else:
            cur_text = Path(cur_path).read_text(encoding="utf-8", errors="replace")
        if not is_test_path(cur_path) and Path(cur_path).suffix in {".java", ".kt"}:
            stack_code = strip_comments_and_strings(cur_text, is_kt=Path(cur_path).suffix == ".kt")
            for pattern, bucket in (
                (RESILIENCE4J_USAGE_RE, current_resilience4j),
                (SPRING_RETRY_USAGE_RE, current_spring_retry),
            ):
                stack_match = pattern.search(stack_code)
                if stack_match is not None:
                    bucket[cur_path] = stack_code.count("\n", 0, stack_match.start()) + 1

        cur_findings = scan_jvm_file(
            cur_path,
            cur_text,
            boot_major,
            extra_domain_packages=extra_domain_packages,
            helm_multi_replica=helm_multi_replica,
            kotlin_plugins=kotlin_plugins,
        )
        if not cur_findings:
            continue

        base_lines_by_key: dict[tuple[str, str], list[int]] = collections.defaultdict(list)
        base_text: str | None = None
        if args.base:
            base_path = changed[cur_path][1] if cur_path in changed else cur_path
            base_text = read_at_base(args.base, base_path)
            if base_text is not None:
                for line, rule, msg in scan_jvm_file(
                    base_path,
                    base_text,
                    boot_major,
                    extra_domain_packages=extra_domain_packages,
                    helm_multi_replica=helm_multi_replica,
                    kotlin_plugins=kotlin_plugins,
                ):
                    base_lines_by_key[(rule, msg)].append(line)

        by_key: dict[tuple[str, str], list[int]] = collections.defaultdict(list)
        for line, rule, msg in cur_findings:
            by_key[(rule, msg)].append(line)

        for (rule, msg), lines in sorted(by_key.items()):
            base_lines = base_lines_by_key[(rule, msg)]
            fresh = len(lines) - len(base_lines)
            if fresh <= 0:
                continue
            for line in _fresh_finding_lines(lines, cur_text, base_lines, base_text, fresh):
                severity = "WARNING" if rule in WARNING_RULES else "BLOCKER"
                target = warning_report if rule in WARNING_RULES else blocker_report
                target.append(f"{cur_path}:{line}: {severity} [{rule}]: {msg}")

    if args.base and (current_resilience4j or current_spring_retry):
        base_resilience4j = _base_stack_files(args.base, RESILIENCE4J_USAGE_RE, RESILIENCE4J_GREP_RE)
        base_spring_retry = _base_stack_files(args.base, SPRING_RETRY_USAGE_RE, SPRING_RETRY_GREP_RE)
        current_all_resilience4j = _current_stack_files(
            RESILIENCE4J_USAGE_RE, RESILIENCE4J_GREP_RE, untracked, staged=staged
        )
        current_all_spring_retry = _current_stack_files(
            SPRING_RETRY_USAGE_RE, SPRING_RETRY_GREP_RE, untracked, staged=staged
        )
        base_mixed = bool(base_resilience4j and base_spring_retry)
        current_mixed = bool(current_all_resilience4j and current_all_spring_retry)
        same_file_mixed = any(
            path in current_resilience4j and path in current_spring_retry
            for path in current_resilience4j
        )
        if current_mixed and not base_mixed and not same_file_mixed:
            if base_resilience4j:
                new_paths = current_all_spring_retry - base_spring_retry
            elif base_spring_retry:
                new_paths = current_all_resilience4j - base_resilience4j
            else:
                new_paths = current_all_resilience4j | current_all_spring_retry
            if args.file:
                new_paths &= target_set
            for path in sorted(new_paths):
                line = current_spring_retry.get(path) or current_resilience4j.get(path)
                if line is None:
                    continue
                blocker_report.append(
                    f"{path}:{line}: BLOCKER [mixed-resilience-stack]: Resilience4j and Spring Retry/"
                    "@EnableResilientMethods are mixed across production files; standardize on Resilience4j "
                    "and remove the Spring retry stack from the call path"
                )

    report = blocker_report + warning_report
    if report:
        print("\n".join(report))

    boot_note = ""
    if boot_major is None and all_jvm and not args.file:
        boot_note = " [boot: unknown — rules 7-9 skipped]"

    warn_suffix = f" ({len(warning_report)} warnings)" if warning_report else ""
    if blocker_report:
        print(f"JVM-INVARIANTS: FAIL ({len(blocker_report)} blockers){warn_suffix}{boot_note}")
        return 1
    print(f"JVM-INVARIANTS: PASS (0 blockers){warn_suffix}{boot_note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
