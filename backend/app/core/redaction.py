"""Removes secrets from text before it leaves the platform for the AI provider.

This is a safety net, not a guarantee: it catches common credential formats and card
numbers. Documents classified "restringido" are never sent at all (see services/chat.py).
"""

from __future__ import annotations

import re

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("clave privada", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S)),
    ("token JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    ("clave de API", re.compile(r"\b(?:sk-ant-[A-Za-z0-9_-]{20,}|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}"
                                r"|ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|xox[abprs]-[A-Za-z0-9-]{10,}"
                                r"|AIza[0-9A-Za-z_-]{35})\b")),
    ("cadena de conexión", re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s:/@]+:[^\s@/]+@[^\s]+", re.I)),
    ("contraseña", re.compile(r"(?i)\b(contrase(?:ñ|n)a|password|passwd|pwd|clave|secret[o]?|api[_ -]?key|token)"
                              r"(\s*[:=]\s*)(\"[^\"]+\"|'[^']+'|\S+)")),
]
_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")


def _luhn(digits: str) -> bool:
    total, alt = 0, False
    for d in reversed(digits):
        n = int(d)
        if alt:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
        alt = not alt
    return total % 10 == 0


def redact(text: str) -> tuple[str, int]:
    """Returns (clean text, number of redactions)."""
    count = 0

    def mark(kind: str):
        def _sub(m: re.Match[str]) -> str:
            nonlocal count
            count += 1
            if kind == "contraseña":
                return f"{m.group(1)}{m.group(2)}[{kind} omitida]"
            return f"[{kind} omitida]"
        return _sub

    for kind, pattern in _PATTERNS:
        text = pattern.sub(mark(kind), text)

    def card(m: re.Match[str]) -> str:
        nonlocal count
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19 and _luhn(digits):
            count += 1
            return "[número de tarjeta omitido]"
        return m.group(0)

    return _CARD.sub(card, text), count
