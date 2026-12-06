"""The cross-check of the vision's recommended option trade against option_fit (order 16 point 7).

- method: the vision's structure must be in option_fit's fitting set for the same inputs, with the same strikes;
  otherwise "method mismatch" with both answers;
- calc: the vision's numbers (net per lot, max profit / loss, breakevens) must equal option_fit's for that structure
  within CALC_TOLERANCE_PCT (at least CALC_TOLERANCE_ABS rupees); otherwise "calc mismatch" with both answers;
- approve: the vision's structure only when both pass; else option_fit's top structure (None when there is none).
Lots are never taken from the vision (order 16 point 8): the caller uses the owner's setting.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.option_fit import method as M

CALC_TOLERANCE_PCT = 1.0       # OF-Q9 default
CALC_TOLERANCE_ABS = 1.0       # rupees


def _num(x: Any) -> float | None:
    if isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        return float(x)
    if isinstance(x, Mapping):
        for k in ("value", "per_lot", "amount", "price"):
            if k in x:
                return _num(x[k])
    return None


def _nums(x: Any) -> list[float]:
    if isinstance(x, (list, tuple)):
        return sorted(v for v in (_num(i) for i in x) if v is not None)
    v = _num(x)
    return [] if v is None else [v]


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= max(CALC_TOLERANCE_ABS, abs(b) * CALC_TOLERANCE_PCT / 100.0)


def _legs(o: Mapping[str, Any]) -> list[tuple]:
    out = []
    for g in o.get("legs") or []:
        if not isinstance(g, Mapping):
            continue
        right = {"CALL": "CE", "PUT": "PE"}.get(str(g.get("type", "")).upper(), str(g.get("type", "")).upper())
        k = _num(g.get("strike"))
        if k is not None:
            out.append((str(g.get("action", "")).upper(), right, k))
    return sorted(out)


def cross_check(vision_option: Mapping[str, Any] | None, result: Mapping[str, Any]) -> dict:
    """{method_ok, calc_ok, method_mismatch, calc_mismatch: [lines], vision: {...}, option_fit: {...} | None,
    approve: "vision" | "option_fit_top" | None, approve_structure}."""
    ranked = list(result.get("structures") or [])
    top = ranked[0] if ranked else None
    out: dict[str, Any] = {"method_ok": False, "calc_ok": False, "method_mismatch": None, "calc_mismatch": [],
                           "vision": None, "option_fit": None, "approve": None, "approve_structure": None}
    if not isinstance(vision_option, Mapping) or not vision_option.get("legs"):
        out["method_mismatch"] = "the vision gave no option trade"
    else:
        name = M.canonical(vision_option.get("structure"))
        out["vision"] = {"structure": vision_option.get("structure"), "legs": _legs(vision_option)}
        mine = next((r for r in ranked if r["structure"] == name), None) if name else None
        if mine is None:
            fitting = ", ".join(r["structure"] for r in ranked) or "none"
            out["method_mismatch"] = (f"'{vision_option.get('structure')}' is not in option_fit's fitting set ({fitting})")
        else:
            my_legs = sorted((g["direction"], g["option_type"], float(g["strike"])) for g in mine["legs"])
            out["option_fit"] = {"structure": mine["structure"], "legs": my_legs}
            if sorted(set(my_legs)) != sorted(set(out["vision"]["legs"])):      # a ratio leg may be listed once or twice
                out["method_mismatch"] = f"strikes differ: vision {out['vision']['legs']} vs option_fit {my_legs}"
            else:
                out["method_ok"] = True
            m = mine["metrics"]
            pairs = (("net per lot", _num(vision_option.get("net_per_lot")), m["net_per_lot"]),
                     ("max profit", _num(vision_option.get("max_profit")), m["max_profit_per_lot"]),
                     ("max loss", _num(vision_option.get("max_loss")), m["max_loss_per_lot"]))
            for label, v, f in pairs:
                if v is None or f is None:
                    continue
                if not (_close(abs(v), abs(f))):
                    out["calc_mismatch"].append(f"{label}: vision {v:g} vs option_fit {f:g}")
            vb, fb = _nums(vision_option.get("breakeven")), sorted(m["breakevens"])
            if vb and fb and (len(vb) != len(fb) or not all(_close(a, b) for a, b in zip(vb, fb))):
                out["calc_mismatch"].append(f"breakeven: vision {vb} vs option_fit {fb}")
            out["calc_ok"] = not out["calc_mismatch"]
    if out["method_ok"] and out["calc_ok"]:
        out["approve"], out["approve_structure"] = "vision", out["option_fit"]["structure"]
    elif top is not None:
        out["approve"], out["approve_structure"] = "option_fit_top", top["structure"]
    return out
