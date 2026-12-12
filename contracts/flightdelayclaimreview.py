# { "Depends": "py-genlayer:kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0" }

"""FlightDelayClaimReview - airline flight-delay compensation claim review
by GenLayer consensus.

A passenger whose flight was delayed wants to know whether their
compensation claim against the airline is justified before filing it or
disputing a refusal. Anyone registers a claim with the airline name, the
flight number, the route, the scheduled and actual times (or delay
summary), the delay in whole hours, the ticket price in whole USD, the
compensation claimed in whole USD, and the evidence text and/or a URL to
the evidence (boarding pass, airline delay notice, booking confirmation,
airport departure board). Anyone triggers a review. The leader fetches
the evidence (stored text, plus the linked page when a URL is given) and
an LLM reviews the claim, returning strict JSON with a verdict
(approved / partial / denied), scores 0-100 for delay-evidence strength,
airline responsibility and compensation fairness, and a short rationale;
the total is the deterministic sum of the three scores (0-300). Every
validator independently re-fetches the same evidence and re-runs the
review; consensus accepts only when the verdict matches exactly AND the
total scores agree within +/-10 points, so no single leader can set a
verdict alone. The owner can close a claim; the submitter can withdraw
their own open claim. No money moves in this contract - no GEN transfers,
no payments.

Written for the GenLayer v0.6 SDK (py-genlayer:kzybg95x...): storage types
and the storage decorator come from genlayer.storage, the sender is
gl.message.sender_address, and consensus uses gl.vm.run_nondet.
"""

import json
import re
from dataclasses import dataclass

import genlayer as gl
from genlayer import Address, u256
from genlayer.storage import DynArray, TreeMap, allow as allow_storage

ERROR_EXPECTED = "[EXPECTED]"
ERROR_EXTERNAL = "[EXTERNAL]"
ERROR_TRANSIENT = "[TRANSIENT]"
ERROR_LLM = "[LLM_ERROR]"

MAX_EVIDENCE_CHARS = 6000
PAGE_CHARS = 6000

VERDICTS = ("approved", "partial", "denied")


def _verdict_band(total: int) -> str:
    if total >= 240:
        return "approved"
    if total >= 150:
        return "partial"
    return "denied"


def _clamp_score(value: int) -> int:
    if value < 0:
        return 0
    if value > 100:
        return 100
    return value


def _parse_score(analysis: dict, key: str, alts: tuple) -> int:
    """Extract one 0-100 score from an LLM response, defensively."""
    raw = analysis.get(key)
    if raw is None:
        for alt in alts:
            if alt in analysis:
                raw = analysis[alt]
                break
    if raw is None:
        raise gl.vm.UserError(f"{ERROR_LLM} Missing '{key}'. Keys: {list(analysis.keys())}")
    try:
        return _clamp_score(int(round(float(str(raw).strip()))))
    except (ValueError, TypeError):
        raise gl.vm.UserError(f"{ERROR_LLM} Non-numeric '{key}': {raw}")


def _parse_review(analysis) -> dict:
    """Parse verdict, three scores and rationale from an LLM response."""
    if isinstance(analysis, str):
        first = analysis.find("{")
        last = analysis.rfind("}")
        if first < 0 or last < 0 or last <= first:
            raise gl.vm.UserError(f"{ERROR_LLM} LLM returned no JSON object")
        text = analysis[first : last + 1]
        text = re.sub(r",(?!\s*?[\{\[\"\'\w])", "", text)
        try:
            analysis = json.loads(text)
        except Exception as e:
            raise gl.vm.UserError(f"{ERROR_LLM} LLM JSON unparseable: {e}")
    if not isinstance(analysis, dict):
        raise gl.vm.UserError(f"{ERROR_LLM} Non-dict LLM response: {type(analysis)}")
    evidence_score = _parse_score(analysis, "delay_evidence_score", ("evidence", "delay_evidence", "evidence_strength"))
    responsibility_score = _parse_score(analysis, "airline_responsibility_score", ("responsibility", "airline_responsibility"))
    fairness_score = _parse_score(analysis, "compensation_fairness_score", ("fairness", "compensation_fairness", "compensation"))
    total = evidence_score + responsibility_score + fairness_score
    verdict = analysis.get("verdict", "")
    if verdict is None:
        verdict = ""
    verdict = str(verdict).strip().lower()
    if verdict not in VERDICTS:
        verdict = _verdict_band(total)
    rationale = analysis.get("rationale", "")
    if rationale is None:
        rationale = ""
    rationale = str(rationale)[:500]
    return {
        "verdict": verdict,
        "delay_evidence_score": evidence_score,
        "airline_responsibility_score": responsibility_score,
        "compensation_fairness_score": fairness_score,
        "total_score": total,
        "rationale": rationale,
    }


def _result_message(res) -> str:
    """Message text of a leader Result (UserError carries .data, VMError .message)."""
    if hasattr(res, "data"):
        return str(res.data)
    if hasattr(res, "message"):
        return str(res.message)
    return str(res)


def _handle_leader_error(leaders_res, leader_fn) -> bool:
    leader_msg = _result_message(leaders_res)
    try:
        leader_fn()
        return False
    except gl.vm.UserError as e:
        validator_msg = str(e.data) if hasattr(e, "data") else str(e)
        if validator_msg.startswith(ERROR_EXPECTED) or validator_msg.startswith(ERROR_EXTERNAL):
            return validator_msg == leader_msg
        if validator_msg.startswith(ERROR_TRANSIENT) and leader_msg.startswith(ERROR_TRANSIENT):
            return True
        return False
    except Exception:
        return False


@allow_storage
@dataclass
class FlightDelayClaim:
    submitter: Address
    airline_name: str
    flight_number: str
    route: str
    schedule_info: str
    delay_hours: u256
    ticket_price_usd: u256
    compensation_claimed_usd: u256
    evidence_text: str
    evidence_url: str
    status: str
    verdict: str
    delay_evidence_score: u256
    airline_responsibility_score: u256
    compensation_fairness_score: u256
    total_score: u256
    rationale: str


class FlightDelayClaimReview(gl.contract.Contract):
    owner: Address
    claims: TreeMap[str, FlightDelayClaim]
    claim_ids: DynArray[str]
    claim_count: u256

    def __init__(self):
        self.owner = gl.message.sender_address
        self.claim_count = u256(0)

    def _fetch_page(self, url: str) -> str:
        """Fetch one URL, classifying failures for consensus."""
        res = gl.nondet.web.get(url)
        if res.status == 200:
            pass
        elif 400 <= res.status < 500:
            raise gl.vm.UserError(f"{ERROR_EXTERNAL} URL returned {res.status}: {url}")
        else:
            raise gl.vm.UserError(f"{ERROR_TRANSIENT} URL returned {res.status}: {url}")
        try:
            return res.body.decode("utf-8", errors="ignore")[:PAGE_CHARS]
        except Exception:
            raise gl.vm.UserError(f"{ERROR_TRANSIENT} Page undecodable: {url}")

    @gl.public.write
    def register_claim(
        self,
        claim_id: str,
        airline_name: str,
        flight_number: str,
        route: str,
        schedule_info: str,
        delay_hours: u256,
        ticket_price_usd: u256,
        compensation_claimed_usd: u256,
        evidence_text: str,
        evidence_url: str,
    ) -> str:
        if claim_id is None or claim_id.strip() == "":
            raise gl.vm.UserError(f"{ERROR_EXPECTED} claim_id must not be empty")
        if airline_name is None or airline_name.strip() == "":
            raise gl.vm.UserError(f"{ERROR_EXPECTED} airline_name must not be empty")
        if flight_number is None or flight_number.strip() == "":
            raise gl.vm.UserError(f"{ERROR_EXPECTED} flight_number must not be empty")
        if claim_id in self.claims:
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Claim already exists: {claim_id}")
        has_evidence = evidence_text.strip() != "" or evidence_url.strip() != ""
        if not has_evidence:
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Evidence text or evidence URL is required")
        claim = FlightDelayClaim(
            submitter=gl.message.sender_address,
            airline_name=airline_name,
            flight_number=flight_number,
            route=route,
            schedule_info=schedule_info,
            delay_hours=delay_hours,
            ticket_price_usd=ticket_price_usd,
            compensation_claimed_usd=compensation_claimed_usd,
            evidence_text=evidence_text,
            evidence_url=evidence_url,
            status="pending",
            verdict="unreviewed",
            delay_evidence_score=u256(0),
            airline_responsibility_score=u256(0),
            compensation_fairness_score=u256(0),
            total_score=u256(0),
            rationale="",
        )
        self.claims[claim_id] = claim
        self.claim_ids.append(claim_id)
        self.claim_count = self.claim_count + u256(1)
        return claim_id

    @gl.public.write
    def review_claim(self, claim_id: str) -> dict:
        if claim_id not in self.claims:
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Unknown claim: {claim_id}")
        claim = self.claims[claim_id]
        if claim.status == "closed":
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Claim is closed: {claim_id}")
        if claim.status == "withdrawn":
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Claim is withdrawn: {claim_id}")
        # Copy plain values out of storage: the nondet closures must only
        # capture plain data, never a storage-backed object.
        airline_name = claim.airline_name
        flight_number = claim.flight_number
        route = claim.route
        schedule_info = claim.schedule_info
        delay_hours = claim.delay_hours
        ticket_price_usd = claim.ticket_price_usd
        compensation_claimed_usd = claim.compensation_claimed_usd
        evidence_text = claim.evidence_text
        evidence_url = claim.evidence_url

        def leader_fn():
            evidence_parts = []
            evidence_parts.append("AIRLINE:\n" + airline_name[:MAX_EVIDENCE_CHARS])
            evidence_parts.append("FLIGHT NUMBER:\n" + flight_number[:MAX_EVIDENCE_CHARS])
            if route.strip() != "":
                evidence_parts.append("ROUTE:\n" + route[:MAX_EVIDENCE_CHARS])
            if schedule_info.strip() != "":
                evidence_parts.append("SCHEDULED / ACTUAL TIMES:\n" + schedule_info[:MAX_EVIDENCE_CHARS])
            evidence_parts.append("DELAY (WHOLE HOURS):\n" + str(int(delay_hours)))
            evidence_parts.append("TICKET PRICE (USD):\n" + str(int(ticket_price_usd)))
            evidence_parts.append("COMPENSATION CLAIMED (USD):\n" + str(int(compensation_claimed_usd)))
            if evidence_text.strip() != "":
                evidence_parts.append("EVIDENCE TEXT:\n" + evidence_text[:MAX_EVIDENCE_CHARS])
            if evidence_url.strip() != "":
                page = self._fetch_page(evidence_url)
                evidence_parts.append("EVIDENCE FETCHED FROM URL:\n" + page)
            if len(evidence_parts) == 0:
                raise gl.vm.UserError(f"{ERROR_EXPECTED} No evidence could be retrieved for {claim_id}")
            evidence = "\n\n".join(evidence_parts)
            prompt = (
                "Flight delay compensation claim review. Judge whether "
                "this passenger's compensation claim against the airline "
                "is justified, using only the evidence below. Score each "
                "area 0-100. Delay-evidence strength: a high score when "
                "the scheduled and actual times, the stated delay hours "
                "and the supporting evidence (boarding pass, airline "
                "delay notice, booking confirmation) agree with each "
                "other and show a long delay, typically 3 hours or more; "
                "a low score when times are missing, inconsistent, or "
                "the delay was short. Airline responsibility: a high "
                "score when the delay was caused by matters within the "
                "airline's control (technical fault, crew shortage, late "
                "inbound aircraft of the same airline, overbooking) and "
                "the airline gave little care (no meals, hotel or "
                "rebooking); a low score when the cause was outside its "
                "control (severe weather, air-traffic restrictions, "
                "airport closure) or the airline already provided full "
                "care and rebooking. Compensation fairness: a high score "
                "when the amount claimed is reasonable for the delay "
                "length, route distance and ticket price, in line with "
                "common fixed compensation bands for long delays; a low "
                "score when the amount claimed is far above the ticket "
                "price or typical bands, or the delay does not qualify. "
                "Verdict: approved if the total is >= 240, partial if "
                ">= 150, otherwise denied. Return ONLY strict JSON with "
                "the verdict, the three scores and a short rationale: "
                '{"verdict": "approved", "delay_evidence_score": 0, '
                '"airline_responsibility_score": 0, '
                '"compensation_fairness_score": 0, "rationale": "..."}.\n\n'
                f"EVIDENCE:\n{evidence}"
            )
            analysis = gl.nondet.exec_prompt(prompt, response_format="text")
            # NOTE: response_format="text" (not "json") on purpose. The v0.6
            # SDK decodes a "json" response by json.loads-ing text, while the
            # direct-test mocks auto-parse JSON strings into dicts, so the two
            # disagree; _parse_review defensively handles both str and dict,
            # and works identically against the live LLM either way.
            return _parse_review(analysis)

        def validator_fn(leaders_res: gl.vm.Result) -> bool:
            if not isinstance(leaders_res, gl.vm.Return):
                return _handle_leader_error(leaders_res, leader_fn)
            validator_result = leader_fn()
            leader_total = leaders_res.calldata["total_score"]
            validator_total = validator_result["total_score"]
            if leader_total > validator_total + 10 or leader_total < validator_total - 10:
                return False
            if leaders_res.calldata["verdict"] != validator_result["verdict"]:
                return False
            return True

        result = gl.vm.run_nondet(leader_fn, validator_fn)
        claim = self.claims[claim_id]
        claim.verdict = result["verdict"]
        claim.delay_evidence_score = u256(result["delay_evidence_score"])
        claim.airline_responsibility_score = u256(result["airline_responsibility_score"])
        claim.compensation_fairness_score = u256(result["compensation_fairness_score"])
        claim.total_score = u256(result["total_score"])
        claim.rationale = result["rationale"]
        claim.status = "reviewed"
        self.claims[claim_id] = claim
        return result

    @gl.public.write
    def close_claim(self, claim_id: str) -> None:
        if gl.message.sender_address != self.owner:
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Only owner can close claims")
        if claim_id not in self.claims:
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Unknown claim: {claim_id}")
        claim = self.claims[claim_id]
        if claim.status == "closed":
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Claim already closed: {claim_id}")
        claim.status = "closed"
        self.claims[claim_id] = claim

    @gl.public.write
    def withdraw_claim(self, claim_id: str) -> None:
        if claim_id not in self.claims:
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Unknown claim: {claim_id}")
        claim = self.claims[claim_id]
        if gl.message.sender_address != claim.submitter:
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Only the submitter can withdraw a claim")
        if claim.status != "pending":
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Only an open claim can be withdrawn: {claim_id}")
        claim.status = "withdrawn"
        self.claims[claim_id] = claim

    @gl.public.view
    def get_claim(self, claim_id: str) -> dict:
        if claim_id not in self.claims:
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Unknown claim: {claim_id}")
        claim = self.claims[claim_id]
        return {
            "claim_id": claim_id,
            "submitter": claim.submitter.as_hex,
            "airline_name": claim.airline_name,
            "flight_number": claim.flight_number,
            "route": claim.route,
            "schedule_info": claim.schedule_info,
            "delay_hours": int(claim.delay_hours),
            "ticket_price_usd": int(claim.ticket_price_usd),
            "compensation_claimed_usd": int(claim.compensation_claimed_usd),
            "evidence_text": claim.evidence_text,
            "evidence_url": claim.evidence_url,
            "status": claim.status,
            "verdict": claim.verdict,
            "delay_evidence_score": int(claim.delay_evidence_score),
            "airline_responsibility_score": int(claim.airline_responsibility_score),
            "compensation_fairness_score": int(claim.compensation_fairness_score),
            "total_score": int(claim.total_score),
            "rationale": claim.rationale,
        }

    @gl.public.view
    def get_claim_count(self) -> u256:
        return self.claim_count

    @gl.public.view
    def get_claim_ids(self) -> DynArray[str]:
        return self.claim_ids
