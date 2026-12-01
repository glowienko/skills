# Kotlin Sonar rule guidance

These are decision aids, not mechanical rewrites. The fetched rule key, message, and
actual control flow remain authoritative. Preserve behavior and run focused tests
after every change.

## `java:S1142`: too many return statements

Prefer a `when` expression when the branches classify one value. Extracting a named
helper is safer when collapsing returns would hide side effects.

```kotlin
// Bad: repeated exits obscure the complete classification.
fun classify(score: Int): String {
    if (score < 0) return "invalid"
    if (score == 0) return "zero"
    if (score < 10) return "low"
    return "high"
}

// Good: one expression preserves the same cases.
fun classify(score: Int): String = when {
    score < 0 -> "invalid"
    score == 0 -> "zero"
    score < 10 -> "low"
    else -> "high"
}
```

## `java:S2057`: serializable class without `serialVersionUID`

First establish whether Java serialization is part of the class's contract. Removing
`Serializable` changes that contract; add the field when compatibility is required.

```kotlin
data class VehicleDto(...) : Serializable {
    companion object {
        private const val serialVersionUID: Long = 1L
    }
}
```

Remove `Serializable` only after repository usage and framework requirements prove it
is accidental.

## `java:S112`: generic exception raised

Choose an existing domain exception when one matches. Otherwise use a precise standard
exception whose semantics fit; do not invent a type only to satisfy Sonar.

```kotlin
// Bad: callers cannot distinguish the failure.
throw RuntimeException("Vehicle not found: $id")

// Good when absence is the established domain meaning.
throw NoSuchElementException("Vehicle not found: $id")
```

Before replacing an exception, inspect catches, API error mapping, and tests. The
specific type is part of observable behavior.
