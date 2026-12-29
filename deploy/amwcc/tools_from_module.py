#!/usr/bin/env python3
"""AMW-CC: print {"allowed": [...], "disallowed": [...]} from atp_private/amw_vision/claude_code.py ALLOWED_TOOLS /
DISALLOWED_TOOLS (the one source of the tool lists). The module is PARSED, never imported or run (setup.sh runs this as
root). Usage: python3 -I tools_from_module.py <path to claude_code.py>"""
import ast
import json
import sys


def tool_lists(source: str) -> dict:
    found: dict = {}
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name in ("ALLOWED_TOOLS", "DISALLOWED_TOOLS"):
                try:
                    value = ast.literal_eval(node.value)
                except ValueError:
                    raise SystemExit(f"{name} is not a literal tuple") from None
                if not isinstance(value, (tuple, list)) or not value or not all(isinstance(v, str) and v for v in value):
                    raise SystemExit(f"{name} is not a non-empty tuple of strings")
                found["allowed" if name == "ALLOWED_TOOLS" else "disallowed"] = list(value)
    if set(found) != {"allowed", "disallowed"}:
        raise SystemExit("ALLOWED_TOOLS / DISALLOWED_TOOLS not found as literal tuples")
    return found


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as fh:
        print(json.dumps(tool_lists(fh.read())))
