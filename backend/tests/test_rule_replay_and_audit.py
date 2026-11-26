"""Tests for Rule Replay non-mutation guarantee and exception workflow + DB audit triggers."""

from fastapi.testclient import TestClient

from tests.conftest import register_and_get_csrf


def test_rule_replay_compares_draft_without_mutating_active_state(client: TestClient) -> None:
    user = register_and_get_csrf(client, "replay@example.com")
    csrf = user["csrf_token"]
    client.post("/api/imports/load-demo", headers={"X-CSRF-Token": csrf})
    run1 = client.post("/api/runs", json={"as_of_date": "2026-11-12"}, headers={"X-CSRF-Token": csrf}).json()
    run1_id = run1["id"]

    rules_before = client.get("/api/rules").json()
    assert len(rules_before) == 1
    draft_entries = [dict(e) for e in rules_before[0]["entries"]]
    # Change Cashfree CARD rule from 200 bps to 250 bps so CF-PAY-2001 flips FEE_VARIANCE -> MATCHED
    for entry in draft_entries:
        entry.pop("id", None)
        if entry["gateway"] == "CASHFREE" and entry["payment_channel"] == "CARD":
            entry["fee_bps"] = 250

    replay = client.post(
        "/api/rules/replay",
        json={"baseline_run_id": run1_id, "draft_entries": draft_entries},
        headers={"X-CSRF-Token": csrf},
    )
    assert replay.status_code == 200, replay.text
    rdata = replay.json()
    assert rdata["mutated_official_state"] is False
    assert rdata["deltas"]["payment_matched_delta"] == 1
    assert rdata["deltas"]["payment_exceptions_delta"] == -1
    assert any(
        c["reference"] == "CF-PAY-2001"
        and c["baseline_status"] == "FEE_VARIANCE"
        and c["replay_status"] == "MATCHED"
        for c in rdata["sample_affected_cases"]
    )

    # Confirm active rule version and official run were NOT mutated
    rules_after = client.get("/api/rules").json()
    assert len(rules_after) == 1
    cf_card = next(
        e for e in rules_after[0]["entries"] if e["gateway"] == "CASHFREE" and e["payment_channel"] == "CARD"
    )
    assert cf_card["fee_bps"] == 200
    run_after = client.get(f"/api/runs/{run1_id}").json()
    assert run_after["summary_metrics"]["payment_matched"] == run1["summary_metrics"]["payment_matched"]

    # Explicit save creates v2
    save_v2 = client.post(
        "/api/rules",
        json={
            "name": "Cashfree Card 250 bps v2",
            "description": "Updated card tariff",
            "activate": True,
            "entries": draft_entries,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert save_v2.status_code == 201
    assert save_v2.json()["version_number"] == 2
    assert save_v2.json()["is_active"] is True


def test_exception_workflow_trigger_audit_and_immutable_variance(client: TestClient) -> None:
    user = register_and_get_csrf(client, "audit@example.com")
    csrf = user["csrf_token"]
    client.post("/api/imports/load-demo", headers={"X-CSRF-Token": csrf})
    run1 = client.post("/api/runs", json={"as_of_date": "2026-11-12"}, headers={"X-CSRF-Token": csrf}).json()

    ex_list = client.get(f"/api/exceptions?run_id={run1['id']}&search=BATCH-RZP-20261110-01").json()["items"]
    assert len(ex_list) == 1
    hero_ex = ex_list[0]
    ex_id = hero_ex["id"]
    original_variance = hero_ex["signed_variance_paise"]
    assert original_variance == -500

    # Move OPEN -> IN_REVIEW
    in_rev = client.patch(
        f"/api/exceptions/{ex_id}/review",
        json={"review_status": "IN_REVIEW", "reason": "Checking UTR-RZP-88001", "note": "Escalated to nodal ops"},
        headers={"X-CSRF-Token": csrf},
    )
    assert in_rev.status_code == 200

    # Resolve without reason must be rejected
    no_reason = client.patch(
        f"/api/exceptions/{ex_id}/review",
        json={"review_status": "RESOLVED", "reason": "   "},
        headers={"X-CSRF-Token": csrf},
    )
    assert no_reason.status_code == 422

    # Resolve with mandatory reason
    resolved = client.patch(
        f"/api/exceptions/{ex_id}/review",
        json={
            "review_status": "RESOLVED",
            "reason": "Gateway confirmed ₹5 chargeback fee holdback; credit note issued.",
            "note": "Ticket #RZP-9001",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert resolved.status_code == 200
    res_data = resolved.json()
    assert res_data["exception"]["review_status"] == "RESOLVED"
    # Resolving MUST NOT alter underlying calculated variance
    assert res_data["exception"]["signed_variance_paise"] == -500
    assert res_data["exception"]["exposure_paise"] == 500

    # Reopen without reason rejected; with reason succeeds
    reopen_bad = client.patch(
        f"/api/exceptions/{ex_id}/review",
        json={"review_status": "OPEN", "reason": ""},
        headers={"X-CSRF-Token": csrf},
    )
    assert reopen_bad.status_code == 422

    reopened = client.patch(
        f"/api/exceptions/{ex_id}/review",
        json={"review_status": "OPEN", "reason": "Credit note reversed by bank; re-opening dispute."},
        headers={"X-CSRF-Token": csrf},
    )
    assert reopened.status_code == 200
    audit = reopened.json()["audit_events"]
    actions = [a["action_type"] for a in audit]
    assert actions == ["CREATED", "STATUS_CHANGED", "RESOLVED", "REOPENED"]
    assert all(a["actor_email"] == "audit@example.com" for a in audit)
