# PR Mode: Selection Gate and Inline Posting

Use after completing Steps 1–4 of `SKILL.md` for a remote GitHub PR (`pr <n>`).

## Commentable ranges

In PR mode, every inline finding must sit inside the `RIGHT`/`LEFT` hunk ranges printed by `python3 scripts/pr-review.py context <PR>`. Any finding outside a diff hunk goes into the top-level review `body`.

## Step 6: Mandatory selection gate

Present numbered findings (BLOCKERs first) and wait for the user's explicit selection before posting anything:

```text
1. [BLOCKER] src/.../File.kt:45 — nullable dereference
2. [WARNING] src/.../File.java:88 — anemic domain model
Publish which? (all / 1,3 / none) — event: COMMENT or REQUEST_CHANGES?
```

If the user picks `none`, publish nothing and offer to save the findings to `.scratch/review-<PR>.md`.

## Step 7: Hunk-validated post

1. Write only the picked findings to `.scratch/pr-<PR>-review.json`:
   ```json
   {
     "body": "Review summary",
     "comments": [{"path": "src/...", "line": 45, "side": "RIGHT", "body": "..."}]
   }
   ```
   Include `"start_line"` (strictly `< line`, in the same diff hunk) and optional `"start_side"` for multi-line comments. Format each comment body as:
   ~~~markdown
   **<Severity>: <short title>.** <one paragraph: concrete failure scenario>

   **Fix:**
   ```kotlin
   <copy-pasteable change>
   ```
   ~~~
2. Run a dry run and show the summary:
   ```bash
   python3 scripts/pr-review.py post <PR> .scratch/pr-<PR>-review.json --event <EVENT> --dry-run
   ```
3. Publish without `--dry-run`. The script rejects `APPROVE`, missing lines, inverted ranges, and cross-hunk ranges. Fix any validation error and rerun.
4. Report the printed `html_url` along with the published and skipped finding numbers.
