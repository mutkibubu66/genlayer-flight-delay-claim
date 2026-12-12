# FlightDelayClaimReview — GenLayer Intelligent Contract

Airline flight-delay compensation claim review by GenLayer consensus. A
passenger whose flight was delayed wants to know whether their
compensation claim against the airline is justified before filing it or
disputing a refusal. Anyone registers a claim with the airline name, the
flight number, the route, the scheduled and actual times, the delay in
whole hours, the ticket price in whole USD, the compensation claimed in
whole USD, and the evidence text or URL (boarding pass, airline delay
notice, booking confirmation). Anyone triggers a review. The leader
fetches the evidence (stored text, plus the linked page when a URL is
given) and an LLM reviews the claim, returning strict JSON with a verdict
(`approved` / `partial` / `denied`), scores 0-100 for delay-evidence
strength, airline responsibility and compensation fairness, and a short
rationale; the total is the deterministic sum of the three scores
(0-300). Every validator independently re-fetches the same evidence and
re-runs the review; consensus accepts only when the verdict matches
exactly **and** the total scores agree within ±10 points, so no single
leader can set a verdict alone. The owner can close a claim; the
submitter can withdraw their own open claim. No money moves in this
contract — no GEN transfers, no payments.

## Deployed on StudioNet

- **Contract address:** `0x62E2dDfD0307E878673685465dDc03CC43591b43`
- **Deploy tx hash:** `0x4278f7363e6ac1d16cac298d84acc60345fcc9184fc2a08ebae94b056fa92bd5`
- **Consensus:** ACCEPTED
- **Deployer:** `genlayer-builder` (`0x964a26EAE6b98B0B14de7e42175110f50d6e5559`)
- **Deployed:** 2026-12-12 (GenLayer StudioNet, runner
  `py-genlayer:kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0`)
- **Deploy note:** the genlayer CLI interactive keystore password prompt
  rejects piped stdin in this environment, so the deploy was done with
  `deploy.cjs` (genlayer-js direct deploy, same account, same fees:
  executionBudgetPerRound 788520000000000, 10x the floor).

## Live consensus proof (2026-12-12)

Claim `claim-live-001` (Biman Bangladesh Airlines flight BG-147, Dhaka
to Dubai, 2026-12-10 — scheduled departure 09:30, actual 15:45; arrival
19:20 instead of 13:05, over 6 hours late due to a technical fault; no
meal voucher, hotel or rebooking offered; ticket $320, compensation
claimed $400) was registered and reviewed on-chain:

- Register tx
  (`0x18a190146c249b7f033c2b48c087de8df8eff8a362c075ebccfc0f246647c085`)
  — consensus ACCEPTED.
- Review tx
  (`0xf350c32b0392f3c04bd9f66c83f0faad6b175fe9bd83264abe4bf3e47b936a58`)
  — consensus ACCEPTED on the first attempt: **verdict `approved`, total
  275 / 300** (delay-evidence strength 95, airline responsibility 95,
  compensation fairness 85), stored on-chain with the leader's rationale
  ("Scheduled and actual times consistently show a 6h15m delay, supported
  by boarding pass and airline delay notice. The airline cited a
  technical fault within its control and provided no meal, hotel, or
  rebooking. The $400 claim is reasonable for a long delay on this route
  and not far above the $320 ticket price.").

## How it works

- `register_claim(...)` — register a flight-delay compensation claim
  with 10 fields (claim id, airline name, flight number, route,
  scheduled/actual times, delay hours, ticket price in whole USD,
  compensation claimed in whole USD, evidence text, evidence URL).
- `review_claim(claim_id)` — run the consensus review; stores the
  verdict, the three scores, the total and the rationale, and marks the
  claim `reviewed`.
- `close_claim(claim_id)` — owner only; closes a claim so it can no
  longer be reviewed.
- `withdraw_claim(claim_id)` — submitter only, while the claim is still
  open (`pending`).
- `get_claim(claim_id)` / `get_claim_count()` / `get_claim_ids()` — read
  methods.

## Validation

- genvm-lint: AST checks 3/3 passed. Validation reports E101 on the
  runner (known false failure: genvm-lint 0.11.0 expects a `.tar` runner
  bundle, GenVM v0.6 runners are `.zip`).
- Direct tests: 9/9 passing (`pytest tests/direct/`).
- GLSim integration tests: 5/5 passing (`gltest tests/integration/`),
  including a full-consensus review. Note: a fresh install of
  genlayer-test[sim]==0.30.2 needs the calldata patch applied to the
  installed glsim package (`cd.get("method") or cd.get("")` in
  `glsim/engine.py` and `glsim/server.py`) — v0.6 calldata puts the
  method name under the `""` key.

## Project layout

- `contracts/flightdelayclaimreview.py` — the Intelligent Contract
- `tests/direct/` — fast direct-mode tests (mocked LLM)
- `tests/integration/` — GLSim full-consensus tests
- `live_review.cjs` — live on-chain register/review driver (StudioNet)
- `deploy.cjs` — direct deploy driver (genlayer-js)
- `deploy-result.json` / `live-review-result.json` — deploy and
  live-review receipts
