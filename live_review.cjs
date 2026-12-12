/* Live on-chain review for FlightDelayClaimReview on StudioNet.
 * Steps: register | review | read
 * Password is read from the file at runtime and never printed.
 * Fees are passed as JSON via --fees (full distribution + feeValue from
 * `genlayer estimate-fees`, same as the deploy).
 * CONTRACT is filled in from deploy-result.json after deploy.
 */
const fs = require("fs");
const path = require("path");
const { ethers } = require("ethers");
const { createClient, createAccount, chains } = require("genlayer-js");

const HOME = process.env.HOME;
const DEPLOY_RESULT = path.join(HOME, "workspace/genlayer/flight-delay-claim/deploy-result.json");
const CONTRACT = JSON.parse(fs.readFileSync(DEPLOY_RESULT, "utf8")).contractAddress;
const OUT = path.join(HOME, "workspace/genlayer/flight-delay-claim/live-review-result.json");

const CASE_ARGS = [
  "claim-live-001",
  "Biman Bangladesh Airlines",
  "BG-147",
  "Dhaka (DAC) to Dubai (DXB)",
  "Scheduled departure 2026-12-10 09:30, actual departure 15:45; scheduled arrival 13:05, actual arrival 19:20 (6 hours 15 minutes late)",
  6,
  320,
  400,
  "Boarding pass for BG-147 Dhaka to Dubai on 2026-12-10, seat 24A. Airline delay notice at the gate cited a technical fault with the aircraft. Scheduled departure 09:30, actual departure 15:45; arrived Dubai 19:20 instead of 13:05, over 6 hours late. No meal voucher, hotel or rebooking was offered. Ticket cost $320. Claiming $400 compensation for the long delay.",
  "",
];

function log(msg) {
  console.log(`[${new Date().toISOString()}] ${msg}`);
}

function withTimeout(promise, ms, label) {
  let timer;
  const timeout = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error(`TIMEOUT after ${ms}ms: ${label}`)), ms);
  });
  return Promise.race([promise, timeout]).finally(() => clearTimeout(timer));
}

function parseFees(argv) {
  const i = argv.indexOf("--fees");
  if (i < 0) throw new Error("--fees JSON required");
  return JSON.parse(argv[i + 1]);
}

async function main() {
  const step = process.argv[2];
  const pw = fs
    .readFileSync(path.join(HOME, "workspace/genlayer/.builder-account-password"), "utf8")
    .replace(/[\r\n]+$/, "");
  const keystoreJson = fs.readFileSync(
    path.join(HOME, ".genlayer/keystores/genlayer-builder.json"),
    "utf8"
  );
  const wallet = await withTimeout(
    ethers.Wallet.fromEncryptedJson(keystoreJson, pw),
    60000,
    "decrypt keystore"
  );
  const account = createAccount(wallet.privateKey);
  const client = createClient({ chain: chains.studionet, account });
  log(`account: ${wallet.address} chain: ${chains.studionet.name} contract: ${CONTRACT}`);

  if (step === "read") {
    const claim = await withTimeout(
      client.readContract({ address: CONTRACT, functionName: "get_claim", args: ["claim-live-001"] }),
      60000,
      "read get_claim"
    );
    log(`CASE: ${JSON.stringify(claim)}`);
    const count = await client.readContract({ address: CONTRACT, functionName: "get_claim_count", args: [] });
    log(`COUNT: ${count}`);
    return;
  }

  const fees = parseFees(process.argv);
  const method = step === "register" ? "register_claim" : "review_claim";
  const args = step === "register" ? CASE_ARGS : ["claim-live-001"];
  log(`${method}...`);
  const hash = await withTimeout(
    client.writeContract({ address: CONTRACT, functionName: method, args, value: 0n, fees }),
    300000,
    method
  );
  log(`TX_HASH: ${hash}`);
  const receipt = await withTimeout(
    client.waitForTransactionReceipt({ hash, retries: 100, interval: 5000, waitUntil: "decided", fullTransaction: true }),
    900000,
    "waitForTransactionReceipt"
  );
  const status = receipt?.consensus_history?.latestDecision?.status ?? receipt?.status ?? null;
  log(`CONSENSUS: ${status}`);
  log(`RECEIPT: ${JSON.stringify(receipt).slice(0, 2000)}`);
  const prev = fs.existsSync(OUT) ? JSON.parse(fs.readFileSync(OUT, "utf8")) : {};
  // Keep every attempt: on a retry, preserve the earlier attempt under
  // e.g. review_attempt1 instead of overwriting it.
  if (prev[step]) {
    let n = 1;
    while (prev[`${step}_attempt${n}`]) n++;
    prev[`${step}_attempt${n}`] = prev[step];
  }
  prev[step] = { txHash: hash, consensus: status };
  fs.writeFileSync(OUT, JSON.stringify(prev, null, 2));
  if (step === "review") {
    const claim = await withTimeout(
      client.readContract({ address: CONTRACT, functionName: "get_claim", args: ["claim-live-001"] }),
      60000,
      "read get_claim"
    );
    log(`CASE: ${JSON.stringify(claim)}`);
    prev.case = claim;
    fs.writeFileSync(OUT, JSON.stringify(prev, null, 2));
  }
}

main().catch((e) => {
  console.error(`FAILED: ${e && e.stack ? e.stack : e}`);
  process.exit(1);
});
