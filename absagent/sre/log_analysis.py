"""Group log lines into signatures so an incident's dominant errors stand out.

Lines are normalised (timestamps, UUIDs, hex ids, IPs, numbers and quoted values replaced
by placeholders) and grouped. Groups are ranked by severity, then by count.

This module is stdlib-only on purpose: `tools/logs/bin/log_signatures` carries the same
algorithm so the agent can run it inside the sandbox (a test keeps the two in sync).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

_SUBS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?"), "<TS>"),
    (re.compile(r"\b\d{2}:\d{2}:\d{2}(?:[.,]\d+)?\b"), "<TIME>"),
    (re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"), "<UUID>"),
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b"), "<IP>"),
    (re.compile(r"\b0x[0-9a-fA-F]+\b|\b[0-9a-fA-F]{12,}\b"), "<HEX>"),
    (re.compile(r"(?<=-)[a-z0-9]{5,10}(?=\b)"), "<ID>"),
    (re.compile(r'"[^"]{0,200}"'), '"<STR>"'),
    (re.compile(r"\b\d+(?:\.\d+)?(?:ms|s|m|h|Mi|Gi|Ki|MB|GB|KB|%)?\b"), "<N>"),
    (re.compile(r"\s+"), " "),
]

_LEVELS = [
    ("FATAL", re.compile(r"\b(fatal|panic|critical|crit|emerg)\b", re.I)),
    (
        "ERROR",
        re.compile(
            r"\b(\w*error|err|\w*exception|traceback|failed|failure|oomkilled|outofmemory\w*|refused|timeout|timed out)\b",
            re.I,
        ),
    ),
    ("WARN", re.compile(r"\b(warn|warning|deprecated|retry|retrying|backoff)\b", re.I)),
]
_LEVEL_RANK = {"FATAL": 0, "ERROR": 1, "WARN": 2, "INFO": 3}


def normalize(line: str) -> str:
    out = line.strip()
    for pattern, repl in _SUBS:
        out = pattern.sub(repl, out)
    return out.strip()[:300]


def level_of(line: str) -> str:
    for name, pattern in _LEVELS:
        if pattern.search(line):
            return name
    return "INFO"


@dataclass
class LogSignature:
    pattern: str
    level: str
    count: int = 0
    first_index: int = 0
    examples: list[str] = field(default_factory=list)


def cluster(lines: Iterable[str], max_examples: int = 2) -> list[LogSignature]:
    groups: dict[str, LogSignature] = {}
    for i, raw in enumerate(lines):
        if not raw.strip():
            continue
        key = normalize(raw)
        sig = groups.get(key)
        if sig is None:
            sig = groups[key] = LogSignature(pattern=key, level=level_of(raw), first_index=i)
        sig.count += 1
        if len(sig.examples) < max_examples:
            sig.examples.append(raw.strip()[:500])
    return sorted(groups.values(), key=lambda s: (_LEVEL_RANK[s.level], -s.count, s.first_index))


def render(signatures: list[LogSignature], top: int = 15, include_info: bool = False) -> str:
    shown = [s for s in signatures if include_info or s.level != "INFO"][:top]
    if not shown:
        shown = signatures[:top]
    if not shown:
        return "(no log lines)"
    rows = [f"{s.count:>6}x  {s.level:<5}  {s.pattern}\n          e.g. {s.examples[0]}" for s in shown]
    hidden = len(signatures) - len(shown)
    if hidden > 0:
        rows.append(f"({hidden} more signatures not shown)")
    return "\n".join(rows)
