"""AMW vision round 2 re-proof (owner order 15), run on the host by `atp.sh vision-proof`. For each instrument it gathers
the data once (the runner's closed bars, a live option chain snapshot, the owner's settings, horizon, track record), then
makes N vision reads on that same data and writes every answer, chart, message text and the inputs to --out. It sends
nothing to Telegram (sends stay OFF until the owner's APPROVED), stores nothing in the track record and places no order.

python -m app.amw_vision.proof --out /out [--runs 3] [--instruments NIFTY SENSEX]
Exit codes: 0 done, 2 not configured (no owner / broker session / AI key / private files), 1 failed.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

PROVIDER = "anthropic"
FEATURE = "amw_vision_proof"
EST_READ_USD = 1.5      # one Opus read in round 1 cost 1.1-1.3 USD; the cap gate asks with this estimate


def _dump(path: Path, obj: Any) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


async def _context(session: Any, now: datetime) -> tuple[Any, Any, Any, str | None]:
    """(owner user, broker adapter, anthropic client, problem)."""
    from app.ai import byok
    from app.brokers.token_lifecycle import build_adapter
    from app.market_lake.intraday_history import owner_session
    from app.workers.amw_a1_bot import owner_tenant
    tenant = await owner_tenant(session)
    if tenant is None:
        return None, None, None, "the owner's organisation is not configured"
    got = await owner_session(session, tenant, now)
    if got is None:
        return None, None, None, "the owner has no usable broker session now (log in to the broker first)"
    user, record = got
    key = await byok.get_key(session, user, PROVIDER)
    if key is None:
        return user, None, None, "the owner has no Anthropic key connected (AI settings)"
    import anthropic
    client = anthropic.Anthropic(api_key=byok.open_key(key, user=user), timeout=1800, max_retries=2)
    return user, build_adapter(record), client, None


async def _meter(session: Any, user: Any, inst: str, k: int, res: dict) -> None:
    """Counts the read against the owner's own key caps (llm_calls, billed_to_user_key). The private prompt text is not
    copied into the public app's log: the row names the prompt version and the run only."""
    from app.ai.metering import log_call
    from app.ai.providers import Completion
    u = res.get("usage") or {}
    if not res.get("calls"):
        return
    result = Completion(text="", input_tokens=u.get("input_tokens", 0), output_tokens=u.get("output_tokens", 0),
                        cache_read_tokens=u.get("cache_read", 0), cache_write_tokens=u.get("cache_write", 0),
                        model=res.get("model") or "", provider=PROVIDER)
    await log_call(session, tenant_id=user.tenant_id, user_id=user.id, feature=FEATURE, provider=PROVIDER,
                   model=res.get("model") or "", prompt_version=res.get("prompt_version"),
                   system=f"amw vision prompt {res.get('prompt_version')}", user=f"{inst} proof run {k}",
                   response=json.dumps(res.get("json"), ensure_ascii=False) if res.get("json") is not None else None,
                   status="ok" if res.get("ok") else f"error: {res.get('note') or res.get('status')}"[:300],
                   result=result, cost_usd=float(res.get("cost_usd") or 0.0), billed_to_user_key=True)
    await session.commit()


async def run(out: Path, runs: int, instruments: list[str]) -> int:
    from atp_private.amw_vision import run as V
    from atp_private.amw_vision import telegram as TG
    from atp_private.amw_vision.inputs import counts_line

    from app.ai import byok
    from app.amw_a1.chart import stored_settings
    from app.amw_vision import supply as D
    from app.db.session import _session_factory
    from app.me.trade_settings import saved_values
    from app.workers.amw_a1_bot import bot_values

    now = datetime.now(UTC)
    async with _session_factory() as session:
        user, adapter, client, problem = await _context(session, now)
        if problem:
            print(f"vision-proof: {problem}", file=sys.stderr)
            return 2
        raw = await stored_settings(session, user.tenant_id) or {}
        vs = D.parse_vision(raw)
        settings = D.owner_settings(await saved_values(user, session), bot_values(raw))
        summary = []

        async def one(inst: str) -> None:
            idir = out / inst
            idir.mkdir(parents=True, exist_ok=True)
            candles, as_of, notes = await D.candles(session, user, adapter, inst, now)
            if not candles:
                print(f"vision-proof {inst}: no bars ({'; '.join(notes[:3])})", file=sys.stderr)
                summary.append({"instrument": inst, "problem": "no bars", "notes": notes})
                return
            chain, chain_problem = await D.chain(session, adapter, inst, vs.rule_for(inst), now.astimezone(D_IST()).date())
            track = await D.track_items(session, inst)
            data = {"chain": chain, "settings": settings, "horizon": D.horizon(vs), "track": track}
            _dump(idir / "inputs.json", {**data, "as_of": as_of, "notes": notes, "chain_problem": chain_problem,
                                         "expiry_rule": vs.rule_for(inst), "bars": {tf: len(b) for tf, b in candles.items()}})
            _dump(idir / "candles.json", {"as_of": as_of, "candles": candles})
            for k in range(1, runs + 1):
                rdir = idir / f"run{k}"
                rdir.mkdir(exist_ok=True)
                allowed, why = await byok.byok_allowed(session, user.id, PROVIDER, now=datetime.now(UTC),
                                                       estimate_usd=EST_READ_USD)
                if not allowed:
                    print(f"vision-proof {inst} run {k}: stopped ({why})", file=sys.stderr)
                    summary.append({"instrument": inst, "run": k, "problem": why})
                    break
                res = await asyncio.to_thread(V.read, inst, candles, as_of, client=client, settings=V.Settings(), data=data)
                margins = {}
                if res["ok"] and chain:
                    from datetime import date
                    exp = date.fromisoformat(chain["expiry"]) if chain.get("expiry") else None
                    for i, p in enumerate((res["json"].get("q") or {}).get("plans") or []):
                        o = p.get("option") or {}
                        lots = o.get("lots") if isinstance(o.get("lots"), int) else (settings.get("lots") or 1)
                        margins[i] = await D.margin(session, adapter, inst, exp, o.get("legs") or [], int(lots),
                                                    chain.get("lot_size"))
                await _meter(session, user, inst, k, res)
                for tf, png in res["charts"]:
                    (rdir / f"{tf}.png").write_bytes(png)
                if res["json"] is not None:
                    _dump(rdir / "answer.json", res["json"])
                    head = TG.head_html(inst, res["json"], track_line=counts_line(track), margins=margins,
                                        mismatch=res["mismatch"])
                    (rdir / "message.html").write_text(head + "\n\n" + TG.report_html(res["status"], res["json"].get("report_mr") or ""),
                                                       encoding="utf-8")
                meta = {k2: res[k2] for k2 in ("ok", "status", "note", "log", "usage", "cost_usd", "seconds", "calls",
                                               "prompt_version", "model", "mismatch")}
                _dump(rdir / "result.json", {**meta, "margins": margins})
                d = (res["json"] or {}).get("decision") or {}
                line = {"instrument": inst, "run": k, "ok": res["ok"], "status": res["status"], "decision": d.get("action"),
                        "confidence": d.get("confidence_pct"), "cost_usd": round(res["cost_usd"], 3),
                        "seconds": round(res["seconds"]), "mismatch": sum(len(v) for v in res["mismatch"].values()),
                        "note": res["note"]}
                summary.append(line)
                print(json.dumps(line), flush=True)
        for inst in instruments:
            try:
                await one(inst)
            except Exception as exc:  # noqa: BLE001 - one instrument failing must not stop the others
                await session.rollback()
                msg = f"{exc.__class__.__name__}: {str(exc)[:200]}"
                print(f"vision-proof {inst} failed: {msg}", file=sys.stderr)
                summary.append({"instrument": inst, "problem": msg})
        _dump(out / "summary.json", {"at": now, "runs": runs, "instruments": instruments, "lines": summary})
    return 0


def D_IST():  # noqa: N802 - small local alias
    from app.engine_provider.frames import IST
    return IST


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--instruments", nargs="*", default=None)
    a = ap.parse_args(argv)
    if not 1 <= a.runs <= 5:
        print("vision-proof: --runs must be 1-5", file=sys.stderr)
        return 2
    try:
        import atp_private.amw_vision  # noqa: F401
    except ImportError:
        print("vision-proof: the private package (atp_private.amw_vision) is not installed on this host", file=sys.stderr)
        return 2
    from app.amw_vision.supply import DEFAULT_INSTRUMENTS
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    try:
        return asyncio.run(run(out, a.runs, [s.upper() for s in (a.instruments or DEFAULT_INSTRUMENTS)]))
    except Exception as exc:  # noqa: BLE001 - one line for the owner; details in the container log
        print(f"vision-proof failed: {exc.__class__.__name__}: {str(exc)[:200]}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
