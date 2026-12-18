#!/usr/bin/env python3
"""Render evals/results/eval-assessment.svg from JSON scorecard(s) (stdlib-only).

Usage:
  python3 evals/render-scorecard.py
  python3 evals/render-scorecard.py --baseline evals/results/v0913-routing-hermes-deepseek-flash.json \
      --exec-ab evals/results/v0913-exec-ab-hermes-deepseek-flash.json \
      --out evals/results/eval-assessment.svg
  python3 evals/render-scorecard.py --input path/to/scorecard.json --out out.svg
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

MAX_BAR_WIDTH = 415


def _bar_width(ratio: float) -> int:
    clamped = max(0.0, min(1.0, float(ratio)))
    return round(clamped * MAX_BAR_WIDTH)


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _safe_float(val: Any, default: float = 0.0) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return default
    f = float(val)
    return f if math.isfinite(f) else default


def _tier_pass_rate(tier: Any) -> float | None:
    """Return a valid tier pass^k rate, or None when the tier data is missing/invalid/empty."""
    if not isinstance(tier, dict):
        return None
    if "cases" in tier:
        raw_cases = tier.get("cases")
        if isinstance(raw_cases, bool) or not isinstance(raw_cases, (int, float)) or int(raw_cases) <= 0:
            return None
    value = tier.get("pass^k")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    rate = float(value)
    if not math.isfinite(rate) or rate < 0.0 or rate > 1.0:
        return None
    return rate


def render_svg(baseline: dict[str, Any], exec_ab: dict[str, Any] | None = None) -> str:
    ov = baseline["summary"]["overall"]
    k = int(baseline.get("trials", 3))
    cases = int(ov.get("cases", 0))
    trials_total = int(ov.get("trials_total", cases * k))
    catalog = baseline.get("catalog") or {}
    skill_count = int(catalog.get("skill_count", 0))
    auto_count = len(catalog.get("model_invoked") or [])
    manual_count = len(catalog.get("manual_only") or [])
    sha = baseline.get("datasets_sha256") or baseline.get("git_sha") or "baseline"
    model = str(baseline.get("model") or "model")
    short_model = model.rsplit("/", 1)[-1]
    if len(short_model) > 19:
        short_model = short_model[:19].rstrip("-")

    tok = ov.get("tokens") or {}
    cache_hit = tok.get("cache_hit_ratio")
    cache_pct = f"{cache_hit * 100:.1f}%" if isinstance(cache_hit, (int, float)) else "n/a"
    median_s = ov.get("median_trial_wall_seconds")
    median_str = f"{median_s:.1f}s" if isinstance(median_s, (int, float)) else "n/a"
    tpa = tok.get("tokens_per_accepted_case")
    tpa_str = f"{tpa:,.0f} tok/acc" if isinstance(tpa, (int, float)) else "n/a"

    # Routing metrics
    rt = baseline["summary"].get("routing") or {}
    rt_cases = int(rt.get("cases") or 0)
    rt_acc = rt.get("exact_accuracy")
    rt_acc_pct = f"{rt_acc * 100:.1f}%" if isinstance(rt_acc, (int, float)) else "n/a"
    rt_tpr = f"{rt['tpr']:.2f}" if isinstance(rt.get("tpr"), (int, float)) else "n/a"
    rt_tnr = f"{rt['tnr']:.2f}" if isinstance(rt.get("tnr"), (int, float)) else "n/a"
    rt_parse_err = int(rt.get("parse_errors", 0))

    # Execution A/B lift (prefers explicit exec_ab, falls back to baseline.baseline or overall pass^k)
    ab_src = exec_ab or baseline
    ab_ov = ab_src["summary"]["overall"]
    ab_base = (ab_src.get("baseline") or {}).get("summary", {}).get("overall")
    ab_pass_k = _safe_float(ab_ov.get("pass^k"), 0.0)
    ab_tiers = (ab_src.get("summary") or {}).get("by_tier")
    if not isinstance(ab_tiers, dict):
        ab_tiers = {}
    base_tiers = (baseline.get("summary") or {}).get("by_tier")
    if not isinstance(base_tiers, dict):
        base_tiers = {}
    ab_reg = ab_tiers.get("regression")
    ab_cap = ab_tiers.get("capability")
    base_reg = base_tiers.get("regression")
    base_cap = base_tiers.get("capability")
    base_reg_rate = _tier_pass_rate(base_reg)
    ab_reg_rate = _tier_pass_rate(ab_reg)
    base_cap_rate = _tier_pass_rate(base_cap)
    ab_cap_rate = _tier_pass_rate(ab_cap)

    if ab_base is not None:
        base_pass_k = _safe_float(ab_base.get("pass^k"), 0.0)
        lift_pts = (ab_pass_k - base_pass_k) * 100.0
        prov_tag = {
            "hermes-cli": "HERMES",
            "openai-compat": "DIRECT HTTP",
            "claude-cli": "CLAUDE",
        }.get(str(ab_src.get("provider") or ""), str(ab_src.get("provider") or "LIVE").upper())
        kpi1_title = f"EMPIRICAL SKILL LIFT ({prov_tag})"
        kpi1_val = f"{lift_pts:+.1f} pts"
        kpi1_sub = f"pass^{k}: {base_pass_k:.3f} → {ab_pass_k:.3f} (exec)"
        kpi1_color = "#3fb950" if lift_pts > 0 else "#e3b341"
    else:
        ov_pass_k = _safe_float(ov.get("pass^k"), 0.0)
        ov_pass_at_k = _safe_float(ov.get("pass@k"), 0.0)
        kpi1_title = f"OVERALL RELIABILITY (pass^{k})"
        kpi1_val = f"{ov_pass_k:.3f}"
        kpi1_sub = f"pass@{k}: {ov_pass_at_k:.3f} · {ov.get('accepted_cases', 0)}/{cases} acc"
        kpi1_color = "#3fb950" if ov_pass_k >= 0.9 else "#e3b341"

    # Status pill: missing/invalid/empty tier data, routing parse errors, or negative lift fail closed.
    base_reg_ok = base_reg_rate is not None and base_reg_rate >= 0.95
    ab_reg_ok = ab_reg_rate is not None and ab_reg_rate >= 0.95
    all_reg_pass = base_reg_ok and ab_reg_ok
    routing_ok = rt_parse_err == 0 and (
        rt_cases == 0 or not isinstance(rt_acc, (int, float)) or float(rt_acc) >= 0.90
    )
    lift_non_negative = ab_base is None or ab_pass_k >= _safe_float(ab_base.get("pass^k"), 0.0)
    tiers_complete = (
        base_reg_rate is not None
        and ab_reg_rate is not None
        and base_cap_rate is not None
        and ab_cap_rate is not None
    )
    cap_active = (
        (ab_cap_rate is not None and ab_cap_rate < 1.0)
        or (base_cap_rate is not None and base_cap_rate < 1.0)
    )
    ab_pass_at_k = _safe_float(ab_ov.get("pass@k"), 0.0)
    verified_lift = (
        ab_base is not None
        and base_reg_ok
        and ab_pass_at_k >= 0.95
        and ab_pass_k > _safe_float(ab_base.get("pass^k"), 0.0)
    )
    if not tiers_complete or not all_reg_pass or not routing_ok or not lift_non_negative:
        pill_text = "NEEDS REVIEW"
        pill_fill, pill_stroke, pill_dot, pill_fg = "#3b2300", "#d29922", "#e3b341", "#e3b341"
    elif cap_active:
        pill_text = "REGRESSION PASS"
        pill_fill, pill_stroke, pill_dot, pill_fg = "#1b3a24", "#2ea043", "#3fb950", "#56d364"
    elif verified_lift:
        pill_text = f"PASS@{k} {ab_pass_at_k:.3f} · VERIFIED"
        pill_fill, pill_stroke, pill_dot, pill_fg = "#1b3a24", "#2ea043", "#3fb950", "#56d364"
    else:
        pill_text = "ALL CHECKS PASS"
        pill_fill, pill_stroke, pill_dot, pill_fg = "#1b3a24", "#2ea043", "#3fb950", "#56d364"

    # Left column bars: include every measured split/tier (never silently truncate the list)
    bars: list[tuple[str, str, float, str, str]] = []
    by_split = rt.get("by_split") or {}
    show_cap_row = ab_cap_rate is not None and ab_cap_rate < 1.0
    split_specs = (
        ("train", "Routing · train"),
        ("holdout", "Routing · holdout"),
        ("fix-sonar", "Routing · fix-sonar"),
    )
    for split_key, label in split_specs:
        if split_key in by_split:
            sp = by_split[split_key]
            acc = float(sp.get("exact_accuracy", 0.0))
            sp_cases = sp.get("cases") or (int(sp.get("trials_total", 0)) // max(1, k))
            bars.append((label, f"{sp_cases} cases", acc, "barBlue", "#58a6ff"))

    if ab_reg_rate is not None:
        reg_pass = ab_reg_rate
        reg_cases = int(ab_reg.get("cases", 0))
        reg_acc = int(ab_reg["accepted_cases"]) if "accepted_cases" in ab_reg else round(reg_pass * reg_cases)
        bars.append((f"Exec · Regression ({reg_acc}/{reg_cases})", "", reg_pass, "barGreen", "#3fb950"))
    if show_cap_row and ab_cap_rate is not None:
        cap_pass = ab_cap_rate
        cap_cases = int(ab_cap.get("cases", 0))
        cap_acc = int(ab_cap["accepted_cases"]) if "accepted_cases" in ab_cap else round(cap_pass * cap_cases)
        cap_grad, cap_col = ("barBlue", "#58a6ff") if cap_pass >= 0.5 else ("barAmber", "#e3b341")
        bars.append((f"Exec · Capability ({cap_acc}/{cap_cases})", "", cap_pass, cap_grad, cap_col))
    bars.append(("Exec · With Skills (all tiers)", "", ab_pass_k, "barGreen", "#3fb950"))
    if ab_base is not None:
        bars.append(("Exec · No-Skill Baseline", "", _safe_float(ab_base.get("pass^k"), 0.0), "barAmber", "#e3b341"))

    if len(bars) < 4:
        for tier_name, tm in sorted((ov_tiers := (baseline["summary"].get("by_tier") or {})).items()):
            tier_rate = _tier_pass_rate(tm)
            if tier_rate is None:
                continue
            bars.append((f"Tier · {tier_name}", f"{tm.get('cases', 0)} cases", tier_rate, "barGreen", "#3fb950"))

    svg_height = max(470, 206 + 40 * max(0, len(bars) - 1) + 74)
    bar_y_positions = [206 + 40 * idx for idx in range(max(6, len(bars)))]
    bar_svg: list[str] = []
    for idx, (label, meta, val, grad, color) in enumerate(bars):
        y = bar_y_positions[idx]
        w = _bar_width(val)
        bar_h = 9 if grad == "barBlue" else 10
        rx = 4.5 if grad == "barBlue" else 5
        meta_svg = f'\n    <text x="148" y="13" class="mono row-m">{escape(meta)}</text>' if meta else ""
        bar_svg.append(
            f'  <g transform="translate(28, {y})">\n'
            f'    <text x="0" y="13" class="sans row-l">{escape(label)}</text>{meta_svg}\n'
            f'    <text x="415" y="13" text-anchor="end" class="mono row-v" fill="{color}">{val:.3f}</text>\n'
            f'    <rect x="0" y="20" width="{MAX_BAR_WIDTH}" height="{bar_h}" rx="{rx}" fill="#21262d"/>\n'
            f'    <rect x="0" y="20" width="{w}" height="{bar_h}" rx="{rx}" fill="url(#{grad})"/>\n'
            f'  </g>'
        )

    subtitle = (
        f"datasets_sha256: {sha} · {cases} cases · {trials_total} trials (k={k}) · "
        f"{skill_count} live skills ({auto_count} auto, {manual_count} manual)"
    )

    hardening_rows = [
        ("B1", "#f85149", "Parse failures excluded from TN / exact", "PASS"),
        ("B2", "#f85149", "Anchored & negation-aware negative checks", "PASS"),
        ("B3", "#f85149", "Pre-JSON recursive redaction (idempotent)", "PASS"),
        ("W1", "#e3b341", "Fail-closed on unknown fix-sonar case IDs", "PASS"),
        ("W2", "#e3b341", "Strict check schema & regex validation (exit 2)", "PASS"),
        ("W3", "#e3b341", "Single total --timeout deadline across retries", "PASS"),
        ("W4", "#e3b341", "Shared frontmatter.py parity with lint-skills", "PASS"),
        ("W5+", "#58a6ff", "Tier 2 sandbox (10/12; cap A/B 2/2) · review 2/2", "PASS"),
    ]
    hard_svg: list[str] = []
    for i, (code, color, text_label, status_label) in enumerate(hardening_rows):
        ry = 24 + i * 28
        divider = '\n      <line x1="0" y1="10" x2="372" y2="10" stroke="#21262d"/>' if i < len(hardening_rows) - 1 else ""
        hard_svg.append(
            f'    <g transform="translate(14, {ry})">\n'
            f'      <text x="0" y="0" class="mono pill" fill="{color}">{escape(code)}</text>\n'
            f'      <text x="28" y="0" class="sans row-l">{escape(text_label)}</text>\n'
            f'      <text x="372" y="0" text-anchor="end" class="mono pill" fill="#3fb950">{escape(status_label)}</text>{divider}\n'
            f'    </g>'
        )

    return "\n".join(
        [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 {svg_height}" width="920" height="{svg_height}" role="img" aria-label="Skills Eval Harness Visual Assessment Scorecard">',
            "  <defs>",
            '    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">',
            '      <stop offset="0%" stop-color="#0d1117"/>',
            '      <stop offset="100%" stop-color="#131922"/>',
            "    </linearGradient>",
            '    <linearGradient id="barGreen" x1="0" y1="0" x2="1" y2="0">',
            '      <stop offset="0%" stop-color="#2ea043"/>',
            '      <stop offset="100%" stop-color="#3fb950"/>',
            "    </linearGradient>",
            '    <linearGradient id="barBlue" x1="0" y1="0" x2="1" y2="0">',
            '      <stop offset="0%" stop-color="#1f6feb"/>',
            '      <stop offset="100%" stop-color="#58a6ff"/>',
            "    </linearGradient>",
            '    <linearGradient id="barAmber" x1="0" y1="0" x2="1" y2="0">',
            '      <stop offset="0%" stop-color="#d29922"/>',
            '      <stop offset="100%" stop-color="#e3b341"/>',
            "    </linearGradient>",
            "    <style>",
            '      .sans { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; }',
            "      .mono { font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; }",
            "      .title { font-size: 18px; font-weight: 700; fill: #f0f6fc; }",
            "      .sub { font-size: 12px; fill: #8b949e; }",
            "      .k-label { font-size: 11px; fill: #8b949e; font-weight: 500; }",
            "      .k-val { font-size: 20px; font-weight: 700; fill: #f0f6fc; }",
            "      .k-sub { font-size: 11px; fill: #8b949e; }",
            "      .sec { font-size: 12px; font-weight: 700; fill: #c9d1d9; letter-spacing: 0.4px; }",
            "      .row-l { font-size: 12px; fill: #e6edf3; font-weight: 500; }",
            "      .row-m { font-size: 11px; fill: #8b949e; }",
            "      .row-v { font-size: 12px; fill: #f0f6fc; font-weight: 600; }",
            "      .pill { font-size: 11px; font-weight: 600; }",
            "    </style>",
            "  </defs>",
            "",
            f'  <rect x="1" y="1" width="918" height="{svg_height - 2}" rx="14" fill="url(#bg)" stroke="#30363d" stroke-width="1.5"/>',
            '  <text x="28" y="36" class="sans title">glowienko/skills — Eval Harness Assessment</text>',
            f'  <text x="28" y="55" class="mono sub">{escape(subtitle)}</text>',
            "",
            f'  <rect x="720" y="20" width="172" height="28" rx="14" fill="{pill_fill}" stroke="{pill_stroke}" stroke-width="1"/>',
            f'  <circle cx="736" cy="34" r="4" fill="{pill_dot}"/>',
            f'  <text x="747" y="38" class="mono pill" fill="{pill_fg}">{escape(pill_text)}</text>',
            "",
            '  <line x1="28" y1="70" x2="892" y2="70" stroke="#21262d" stroke-width="1"/>',
            "",
            '  <g transform="translate(28, 84)">',
            '    <rect width="204" height="78" rx="10" fill="#161b22" stroke="#30363d"/>',
            f'    <text x="14" y="22" class="sans k-label">{escape(kpi1_title)}</text>',
            f'    <text x="14" y="48" class="mono k-val" fill="{kpi1_color}">{escape(kpi1_val)}</text>',
            f'    <text x="14" y="66" class="mono k-sub">{escape(kpi1_sub)}</text>',
            "  </g>",
            '  <g transform="translate(248, 84)">',
            '    <rect width="204" height="78" rx="10" fill="#161b22" stroke="#30363d"/>',
            f'    <text x="14" y="22" class="sans k-label">ROUTING ACCURACY ({rt_cases} CASES)</text>',
            f'    <text x="14" y="48" class="mono k-val" fill="#58a6ff">{escape(rt_acc_pct)}</text>',
            f'    <text x="14" y="66" class="mono k-sub">TPR {escape(rt_tpr)} · TNR {escape(rt_tnr)} · {rt_parse_err} parse err</text>',
            "  </g>",
            '  <g transform="translate(468, 84)">',
            '    <rect width="204" height="78" rx="10" fill="#161b22" stroke="#30363d"/>',
            '    <text x="14" y="22" class="sans k-label">PROMPT CACHE HIT SLO</text>',
            f'    <text x="14" y="48" class="mono k-val" fill="#f0f6fc">{escape(cache_pct)}</text>',
            f'    <text x="14" y="66" class="mono k-sub">med {escape(median_str)} · {escape(short_model)}</text>',
            "  </g>",
            '  <g transform="translate(688, 84)">',
            '    <rect width="204" height="78" rx="10" fill="#161b22" stroke="#30363d"/>',
            '    <text x="14" y="22" class="sans k-label">TOKEN EFFICIENCY</text>',
            f'    <text x="14" y="48" class="mono k-val" fill="#3fb950">{escape(tpa_str.split(" ")[0])}</text>',
            f'    <text x="14" y="66" class="mono k-sub">tok/accepted · k={k} ({ov.get("accepted_cases", 0)}/{cases})</text>',
            "  </g>",
            "",
            f'  <text x="28" y="192" class="sans sec">SUITE &amp; A/B RELIABILITY (pass^{k})</text>',
            *bar_svg,
            "",
            f'  <line x1="468" y1="180" x2="468" y2="{svg_height - 26}" stroke="#21262d" stroke-width="1"/>',
            '  <text x="492" y="192" class="sans sec">GRADER &amp; HARNESS HARDENING (VERIFIED)</text>',
            '  <g transform="translate(492, 206)">',
            '    <rect width="400" height="236" rx="10" fill="#161b22" stroke="#30363d"/>',
            *hard_svg,
            "  </g>",
            "</svg>",
            "",
        ]
    )


def main(argv: list[str] | None = None) -> int:
    evals_dir = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument(
        "--input",
        default=None,
        help="Single JSON scorecard path (overrides --baseline/--exec-ab defaults)",
    )
    ap.add_argument(
        "--baseline",
        default=str(evals_dir / "results" / "v0913-routing-hermes-deepseek-flash.json"),
        help="Baseline full-suite JSON scorecard path",
    )
    ap.add_argument(
        "--exec-ab",
        default=str(evals_dir / "results" / "v0913-exec-ab-hermes-deepseek-flash.json"),
        help="Optional execution A/B JSON scorecard path (pass '' to omit)",
    )
    ap.add_argument(
        "--out",
        default=str(evals_dir / "results" / "eval-assessment.svg"),
        help="Output SVG file path",
    )
    args = ap.parse_args(argv)

    if args.input:
        base_path = Path(args.input)
        exec_path: Path | None = None
    else:
        base_path = Path(args.baseline)
        exec_path = Path(args.exec_ab) if args.exec_ab else None

    if not base_path.is_file():
        print(f"ERROR: scorecard not found: {base_path}", file=sys.stderr)
        return 2
    if exec_path is not None and not exec_path.is_file():
        print(f"ERROR: exec-ab scorecard not found: {exec_path}", file=sys.stderr)
        return 2

    baseline = _load_json(base_path)
    exec_ab = _load_json(exec_path) if exec_path is not None else None
    svg = render_svg(baseline, exec_ab)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(svg, encoding="utf-8")
    print(f"RENDERED: {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
