/* Direct deploy for FlightDelayClaimReview on StudioNet via genlayer-js.
 * Fallback for the genlayer CLI deploy: the CLI's interactive keystore
 * password prompt does not accept a piped password in this environment.
 * Password is read from the file at runtime and never printed.
 * Fees come from fee-profile.json (estimate-fees output with
 * executionBudgetPerRound raised to 788520000000000, 10x the floor).
 */
const fs = require("fs");
const path = require("path");
const { ethers } = require("ethers");
const { createClient, createAccount, chains } = require("genlayer-js");

const HOME = process.env.HOME;
const DIR = path.join(HOME, "workspace/genlayer/flight-delay-claim");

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

async function main() {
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
  log(`account: ${wallet.address} chain: ${chains.studionet.name}`);

  const code = fs.readFileSync(path.join(DIR, "contracts/flightdelayclaimreview.py"), "utf8");
  const fees = JSON.parse(fs.readFileSync(path.join(DIR, "fee-profile.json"), "utf8"));
  log(`deploying with executionBudgetPerRound=${fees.distribution.executionBudgetPerRound} feeValue=${fees.feeValue}...`);
  const hash = await withTimeout(
    client.deployContract({ code, args: [], fees }),
    300000,
    "deployContract"
  );
  log(`TX_HASH: ${hash}`);
  const receipt = await withTimeout(
    client.waitForTransactionReceipt({ hash, retries: 100, interval: 5000, waitUntil: "decided", fullTransaction: true }),
    900000,
    "waitForTransactionReceipt"
  );
  const status = receipt?.consensus_history?.latestDecision?.status ?? receipt?.status ?? null;
  log(`CONSENSUS: ${status}`);
  log(`RECEIPT: ${JSON.stringify(receipt).slice(0, 3000)}`);
  const contractAddress =
    receipt?.contract_address ?? receipt?.contractAddress ?? receipt?.to_address ?? receipt?.to ?? null;
  log(`CONTRACT_ADDRESS: ${contractAddress}`);
  fs.writeFileSync(
    path.join(DIR, "deploy-result.json"),
    JSON.stringify(
      {
        deployTxHash: hash,
        contractAddress,
        consensus: status,
        deployer: wallet.address,
        network: "studionet",
        date: "2026-12-12",
        runner: "py-genlayer:kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0",
        cli: "genlayer@0.40.3 (deploy via genlayer-js direct; CLI password prompt rejects piped stdin)",
      },
      null,
      2
    )
  );
}

main().catch((e) => {
  console.error(`FAILED: ${e && e.stack ? e.stack : e}`);
  process.exit(1);
});
