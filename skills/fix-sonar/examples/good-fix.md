# Good execution

## Situation

PR 57 returns three findings:

| Key | Rule | Location | Message |
|---|---|---|---|
| `AX1` | `java:S112` | `VehicleService.kt:41` | Define and throw a dedicated exception. |
| `AX2` | `java:S112` | `VehicleService.kt:52` | Define and throw a dedicated exception. |
| `AX3` | `java:S1142` | `RouteClassifier.kt:18` | Reduce the number of returns. |

`AX1` and `AX2` are emitted by calls to the same helper that throws one generic
exception. The repository already has `VehicleNotFoundException` and focused tests.

## Good process

1. Fetch with `sonar-issues.sh --project org_vehicle --pr 57 --json`.
2. Create a three-row ledger before editing.
3. Fix the helper with the existing domain exception and run the focused service test.
4. Mark `AX1` fixed and `AX2` `same-root -> AX1`, citing the shared helper.
5. Rewrite the pure classification branches as one `when` expression and run its test.
6. Run the repository's full build once.

## Good report

```markdown
| Issue | Rule | Outcome | Evidence |
|---|---|---|---|
| AX1 | java:S112 | fixed | `VehicleService.kt`: existing `VehicleNotFoundException`; focused test passed |
| AX2 | java:S112 | same-root -> AX1 | both findings originate in the fixed helper |
| AX3 | java:S1142 | fixed | `RouteClassifier.kt`: exhaustive `when`; focused test passed |

Changed: `VehicleService.kt`, `RouteClassifier.kt`
Validation: focused tests passed; full build passed
Blocked: none
```

This is good because every fetched key is accounted for, grouping has causal evidence,
the exception contract was checked, and validation is observable.
