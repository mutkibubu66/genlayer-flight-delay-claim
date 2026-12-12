"""Integration tests for FlightDelayClaimReview against GLSim (localnet).

Full consensus: leader + validators run the real review flow.
"""

import json

from gltest import get_contract_factory
from gltest.assertions import tx_execution_succeeded

# GLSim has no real LLM key in this environment (no OPENAI/ANTHROPIC key), so
# the consensus review test drives the LLM through GLSim's per-transaction
# mock (validators[0].plugin_config.mock_response.response). The response is
# prose-wrapped JSON, as in the direct tests: GLSim's mock auto-parses a bare
# JSON string into a dict, which the v0.6 text decoder rejects.
MOCK_REVIEW_TEXT = "Review complete.\n" + json.dumps(
    {
        "verdict": "approved",
        "delay_evidence_score": 90,
        "airline_responsibility_score": 85,
        "compensation_fairness_score": 80,
        "rationale": "Boarding pass and airline delay notice confirm a 6-hour delay on flight BG-147 caused by a technical fault, with no meals or hotel provided; the $400 claimed is reasonable for a 6-hour delay on a $320 ticket.",
    }
) + "\nEnd of review."

MOCK_LLM_CONTEXT = {
    "validators": [
        {
            "provider": "glsim",
            "model": "direct",
            "config": {},
            "plugin": "glsim",
            "plugin_config": {
                "mock_response": {
                    "response": {
                        ".*light delay compensation claim review.*": MOCK_REVIEW_TEXT,
                    }
                }
            },
        }
    ]
}

CLAIM_ID = "claim-int-001"
CLAIM_ARGS = [
    CLAIM_ID,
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
]


def test_register_and_count():
    factory = get_contract_factory("FlightDelayClaimReview")
    contract = factory.deploy(args=[])

    receipt = contract.register_claim(args=CLAIM_ARGS).transact()
    assert tx_execution_succeeded(receipt)

    count = contract.get_claim_count(args=[]).call()
    assert int(count) == 1

    claim = contract.get_claim(args=[CLAIM_ID]).call()
    assert "Biman" in claim["airline_name"]
    assert claim["status"] == "pending"
    assert int(claim["total_score"]) == 0


def test_review_reaches_consensus():
    factory = get_contract_factory("FlightDelayClaimReview")
    contract = factory.deploy(args=[])

    receipt = contract.register_claim(args=CLAIM_ARGS).transact()
    assert tx_execution_succeeded(receipt)

    receipt = contract.review_claim(args=[CLAIM_ID]).transact(
        transaction_context=MOCK_LLM_CONTEXT
    )
    assert tx_execution_succeeded(receipt)

    claim = contract.get_claim(args=[CLAIM_ID]).call()
    assert claim["status"] == "reviewed"
    assert int(claim["total_score"]) == 255
    assert claim["verdict"] == "approved"
    assert "technical fault" in claim["rationale"]


def test_duplicate_register_fails():
    factory = get_contract_factory("FlightDelayClaimReview")
    contract = factory.deploy(args=[])

    receipt = contract.register_claim(args=CLAIM_ARGS).transact()
    assert tx_execution_succeeded(receipt)

    receipt = contract.register_claim(args=CLAIM_ARGS).transact()
    assert not tx_execution_succeeded(receipt)


def test_withdraw_claim_flow():
    factory = get_contract_factory("FlightDelayClaimReview")
    contract = factory.deploy(args=[])

    receipt = contract.register_claim(args=CLAIM_ARGS).transact()
    assert tx_execution_succeeded(receipt)

    receipt = contract.withdraw_claim(args=[CLAIM_ID]).transact()
    assert tx_execution_succeeded(receipt)

    claim = contract.get_claim(args=[CLAIM_ID]).call()
    assert claim["status"] == "withdrawn"

    receipt = contract.review_claim(args=[CLAIM_ID]).transact()
    assert not tx_execution_succeeded(receipt)


def test_close_claim_flow():
    factory = get_contract_factory("FlightDelayClaimReview")
    contract = factory.deploy(args=[])

    receipt = contract.register_claim(args=CLAIM_ARGS).transact()
    assert tx_execution_succeeded(receipt)

    receipt = contract.close_claim(args=[CLAIM_ID]).transact()
    assert tx_execution_succeeded(receipt)

    claim = contract.get_claim(args=[CLAIM_ID]).call()
    assert claim["status"] == "closed"

    receipt = contract.review_claim(args=[CLAIM_ID]).transact()
    assert not tx_execution_succeeded(receipt)
