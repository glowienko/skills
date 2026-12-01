# Bad execution

## Bad process

```text
Sonar has several exception and complexity warnings. I replaced RuntimeException
everywhere, added suppressions for the difficult ones, and ran compile. Looks fixed.
```

Failures:

- It never records the fetched issue keys, so findings can silently disappear.
- It bulk-replaces exception types without checking callers, API mapping, or tests.
- It uses suppressions as a shortcut without proving false positives or obtaining
  approval.
- It claims success from compilation alone and omits the repository's full tests.
- It cannot distinguish an independent fix from a shared root cause.

## Bad same-root classification

```text
AX2 is the same rule as AX1, so it is covered.
```

Matching rule keys do not prove a shared root. A valid grouping identifies the same
symbol/configuration and links to an already-applied, validated fix.

## Bad clean result

```text
The API call failed to parse, so there are probably no issues.
```

API, authentication, and project-resolution failures are blocked fetches. Only a
successful zero-issue response is clean.
