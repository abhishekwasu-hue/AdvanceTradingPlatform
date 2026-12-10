"""Owner order (10 Dec): the product is AiAlgoDesk; "ATP" is not used anywhere a user can see it.

Allowed: Python names (a constant like ``ATP``), an exact stored value ``"ATP"`` (settings / sources kept for old rows),
the X-ATP-* webhook header names and ATP-* tags / signing schemes (renamed later with compatibility - OPEN_QUESTIONS BR-Q2).
Files still owned by open pull requests are listed in PENDING and drop out once renamed.
"""
from __future__ import annotations

import io
import re
import tokenize
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
WORD = re.compile(r"\bATP\b")
ALLOWED = (re.compile(r"""(["'])ATP\1"""), re.compile(r"X-ATP-[A-Za-z-]+"), re.compile(r"\bATP-[A-Z]"))
PENDING = {"amw_vision/live.py", "amw_vision/supply.py", "execution/multileg.py", "execution/multileg_smart.py"}


def hits(src: str) -> list[str]:
    out = []
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type not in (tokenize.STRING, tokenize.COMMENT):
            continue
        text = tok.string
        for rule in ALLOWED:
            text = rule.sub("", text)
        if WORD.search(text):
            out.append(f"{tok.start[0]}: {tok.line.strip()[:120]}")
    return out


def test_rule_finds_and_allows():
    assert hits('x = "Made by ATP"\n')
    assert not hits('ATP = "ATP"\nh = "X-ATP-Signature"\nt = b"ATP-RUNNER-1"\n')


def test_no_backend_text_says_atp():
    bad = []
    for path in APP.rglob("*.py"):
        rel = path.relative_to(APP).as_posix()
        if rel in PENDING:
            continue
        bad += [f"{rel}:{h}" for h in hits(path.read_text())]
    assert bad == []
