import json

import pytest

MOCK_REVIEW = {
    "verdict": "approved",
    "delay_evidence_score": 90,
    "airline_responsibility_score": 85,
    "compensation_fairness_score": 80,
    "rationale": "Boarding pass and airline delay notice confirm a 6-hour delay on flight BG-147 caused by a technical fault, with no meals or hotel provided; the $400 claimed is reasonable for a 6-hour delay on a $320 ticket.",
}


def _register(contract, claim_id="claim-001"):
    return contract.register_claim(
        claim_id,
        "Biman Bangladesh Airlines",
        "BG-147",
        "Dhaka (DAC) to Dubai (DXB)",
        "Scheduled departure 2026-12-10 09:30, actual departure 15:45; scheduled arrival 13:05, actual arrival 19:20 (6 hours 15 minutes late)",
        6,
        320,
        400,
        "Boarding pass for BG-147 Dhaka to Dubai on 2026-12-10, seat 24A. "
        "Airline delay notice at the gate cited a technical fault with the "
        "aircraft. Scheduled departure 09:30, actual departure 15:45; "
        "arrived Dubai 19:20 instead of 13:05, over 6 hours late. No meal "
        "voucher, hotel or rebooking was offered. Ticket cost $320. "
        "Claiming $400 compensation for the long delay.",
        "",
    )


def _mock_sources(direct_vm):
    direct_vm.mock_llm(
        r".*light delay compensation claim review.*",
        # Deliberately wrapped in prose: direct-mode mocks auto-parse a bare
        # JSON string into a dict, which the v0.6 text decoder rejects; the
        # contract's defensive parser extracts the {...} block either way.
        "Review complete.\n" + json.dumps(MOCK_REVIEW) + "\nEnd of review.",
    )


def test_register_and_get(direct_vm, direct_deploy, direct_alice):
    contract = direct_deploy("contracts/flightdelayclaimreview.py")
    direct_vm.sender = direct_alice

    _register(contract)
    assert contract.get_claim_count() == 1
    claim = contract.get_claim("claim-001")
    assert "Biman" in claim["airline_name"]
    assert claim["flight_number"] == "BG-147"
    assert claim["status"] == "pending"
    assert claim["total_score"] == 0
    assert claim["verdict"] == "unreviewed"
    assert claim["delay_hours"] == 6
    assert claim["ticket_price_usd"] == 320
    assert claim["compensation_claimed_usd"] == 400
    assert contract.get_claim_ids() == ["claim-001"] or list(contract.get_claim_ids()) == ["claim-001"]


def test_register_duplicate_reverts(direct_vm, direct_deploy, direct_alice):
    contract = direct_deploy("contracts/flightdelayclaimreview.py")
    direct_vm.sender = direct_alice

    _register(contract)
    with direct_vm.expect_revert("already exists"):
        _register(contract)


def test_register_empty_claim_id_reverts(direct_vm, direct_deploy, direct_alice):
    contract = direct_deploy("contracts/flightdelayclaimreview.py")
    direct_vm.sender = direct_alice

    with direct_vm.expect_revert("must not be empty"):
        contract.register_claim(
            "", "Biman Bangladesh Airlines", "BG-147", "Dhaka to Dubai",
            "Delayed 6 hours", 6, 320, 400, "Delayed.", "",
        )


def test_register_no_evidence_reverts(direct_vm, direct_deploy, direct_alice):
    contract = direct_deploy("contracts/flightdelayclaimreview.py")
    direct_vm.sender = direct_alice

    with direct_vm.expect_revert("Evidence text or evidence URL"):
        contract.register_claim(
            "claim-no-ev", "Biman Bangladesh Airlines", "BG-147",
            "Dhaka to Dubai", "Delayed 6 hours", 6, 320, 400, "", "",
        )


def test_review_with_mocked_llm(direct_vm, direct_deploy, direct_alice):
    contract = direct_deploy("contracts/flightdelayclaimreview.py")
    direct_vm.sender = direct_alice
    _mock_sources(direct_vm)

    _register(contract)
    result = contract.review_claim("claim-001")

    assert result["verdict"] == "approved"
    assert result["delay_evidence_score"] == 90
    assert result["airline_responsibility_score"] == 85
    assert result["compensation_fairness_score"] == 80
    assert result["total_score"] == 255

    claim = contract.get_claim("claim-001")
    assert claim["status"] == "reviewed"
    assert claim["total_score"] == 255
    assert claim["verdict"] == "approved"
    assert "technical fault" in claim["rationale"]


def test_review_verdict_band_derived_when_llm_omits_it(direct_vm, direct_deploy, direct_alice):
    contract = direct_deploy("contracts/flightdelayclaimreview.py")
    direct_vm.sender = direct_alice
    direct_vm.mock_llm(
        r".*light delay compensation claim review.*",
        "Review complete.\n" + json.dumps({
            "delay_evidence_score": 30,
            "airline_responsibility_score": 25,
            "compensation_fairness_score": 20,
            "rationale": "Times are inconsistent, the delay was caused by severe weather outside the airline's control, and the amount claimed is far above the ticket price.",
        }) + "\nEnd of review.",
    )

    _register(contract)
    result = contract.review_claim("claim-001")

    assert result["total_score"] == 75
    assert result["verdict"] == "denied"


def test_review_unknown_reverts(direct_vm, direct_deploy, direct_alice):
    contract = direct_deploy("contracts/flightdelayclaimreview.py")
    direct_vm.sender = direct_alice

    with direct_vm.expect_revert("Unknown claim"):
        contract.review_claim("claim-missing")


def test_close_claim_owner_only(direct_vm, direct_deploy, direct_alice, direct_bob):
    direct_vm.sender = direct_alice
    contract = direct_deploy("contracts/flightdelayclaimreview.py")
    _register(contract)

    direct_vm.sender = direct_bob
    with direct_vm.expect_revert("Only owner"):
        contract.close_claim("claim-001")

    direct_vm.sender = direct_alice
    contract.close_claim("claim-001")
    assert contract.get_claim("claim-001")["status"] == "closed"

    with direct_vm.expect_revert("already closed"):
        contract.close_claim("claim-001")

    with direct_vm.expect_revert("is closed"):
        contract.review_claim("claim-001")


def test_withdraw_claim_submitter_only(direct_vm, direct_deploy, direct_alice, direct_bob):
    direct_vm.sender = direct_alice
    contract = direct_deploy("contracts/flightdelayclaimreview.py")
    _register(contract)

    direct_vm.sender = direct_bob
    with direct_vm.expect_revert("Only the submitter"):
        contract.withdraw_claim("claim-001")

    direct_vm.sender = direct_alice
    contract.withdraw_claim("claim-001")
    assert contract.get_claim("claim-001")["status"] == "withdrawn"

    with direct_vm.expect_revert("is withdrawn"):
        contract.review_claim("claim-001")

    with direct_vm.expect_revert("Only an open claim"):
        contract.withdraw_claim("claim-001")
