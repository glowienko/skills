#!/usr/bin/env python3
"""Shared secret and credential detection helpers for glow gates and security-audit."""
from __future__ import annotations

import re

SECRET_LEAF_KEYS = frozenset(
    {
        "password",
        "passwd",
        "secret",
        "clientsecret",
        "apikey",
        "privatekey",
        "accesskey",
        "signingkey",
        "passphrase",
        "token",
        "authtoken",
        "accesstoken",
        "bearertoken",
        "refreshtoken",
    }
)

SAFE_SECRET_VALUE_RE = re.compile(
    r"^(?:\$\{.*\}|ENC\(.*\)|(?:vault:|sm://|gcp-secret:|azure-keyvault:|classpath:|file:).+|"
    r"true|false|null|~|\d+|\*+|__[A-Za-z0-9_.-]+__|<[^>]+>|change[-_]?me|placeholder|example|dummy)$",
    re.IGNORECASE,
)

# High-confidence raw secret patterns for source/config/git-history scanning.
RAW_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private-key-pem", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----")),
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b")),
    ("github-fine-grained-pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{30,}\b")),
    ("slack-token", re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b")),
    ("jdbc-inline-password", re.compile(r"jdbc:[a-z0-9]+://[^\s\"']*[?&]password=([^&\s\"'${}<>]+)", re.IGNORECASE)),
    (
        "uri-inline-credentials",
        re.compile(r"(?:https?|amqp|amqps|redis|rediss|mongodb(?:\+srv)?|postgres(?:ql)?|mysql)://[^/\s:@]+:([^/\s@\"'${}<>]+)@", re.IGNORECASE),
    ),
)

SOURCE_ASSIGN_SECRET_RE = re.compile(
    r"""(?i)\b(?:password|passwd|api[_-]?key|client[_-]?secret|access[_-]?token|private[_-]?key|signing[_-]?key)\b\s*[:=]\s*["']([^"'\n]{6,})["']"""
)


def strip_scalar_quotes(value: str) -> str:
    v = value.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1].strip()
    return v


def is_literal_secret(raw_key: str, raw_val: str) -> bool:
    """Return True when a config property key looks like a credential with a hardcoded non-placeholder value."""
    leaf = raw_key.rsplit(".", 1)[-1]
    leaf_compact = re.sub(r"[^a-z0-9]", "", leaf.lower())
    if leaf_compact not in SECRET_LEAF_KEYS:
        return False
    val = strip_scalar_quotes(raw_val)
    if not val:
        return False
    if SAFE_SECRET_VALUE_RE.match(val):
        return False
    return True


def scan_text_for_raw_secrets(text: str, *, include_assignments: bool = False) -> list[tuple[int, str, str]]:
    """Scan arbitrary text for high-confidence hardcoded secrets. Returns (lineno, rule_id, summary)."""
    findings: list[tuple[int, str, str]] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        for rule_id, pattern in RAW_SECRET_PATTERNS:
            if pattern.search(line):
                findings.append((lineno, rule_id, f"hardcoded secret pattern `{rule_id}` detected"))
        if include_assignments:
            for m in SOURCE_ASSIGN_SECRET_RE.finditer(line):
                val = m.group(1).strip()
                if val and not SAFE_SECRET_VALUE_RE.match(val):
                    findings.append((lineno, "hardcoded-secret-assignment", "hardcoded credential literal in source"))
    return findings
