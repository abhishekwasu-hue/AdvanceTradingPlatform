"""BSK-DEF (owner, 18 + 23 Dec): "Default trigger fire by itself" and "Order type NRML" are the owner's starting values in
the Trade settings registry (`default_by: owner`); `saved` stays only what the trader saved himself."""
from app.me import trade_settings as ts


def test_owner_start_values():
    assert ts.BY_KEY["automation.plan_trigger_action"].default == "AUTO"
    assert ts.BY_KEY["automation.plan_trigger_action"].default_by == "owner"
    assert ts.BY_KEY["order_defaults.product"].default == "NRML"
    assert ts.BY_KEY["order_defaults.product"].default_by == "owner"


def test_view_marks_unsaved_and_carries_the_start():
    fields = {f["key"]: f for s in ts.view({}, admin=False)["sections"] for f in s["fields"]}
    for key, start in (("automation.plan_trigger_action", "AUTO"), ("order_defaults.product", "NRML")):
        assert fields[key]["saved"] is False and fields[key]["value"] is None
        assert fields[key]["default"] == start and fields[key]["default_by"] == "owner"
    saved = {f["key"]: f for s in ts.view({"order_defaults.product": "MIS"}, admin=False)["sections"] for f in s["fields"]}
    assert saved["order_defaults.product"]["saved"] is True and saved["order_defaults.product"]["value"] == "MIS"
