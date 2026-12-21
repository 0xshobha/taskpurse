import { ExampleCommand } from "../example-command";
import Link from "next/link";
import { canonical } from "../site";
export const metadata = {
  title: "Nightshift developer guide",
  description:
    "Use TaskPurse’s public read API to check USDC movements, investigate claims and verify Stellar Testnet transfers.",
  alternates: canonical("/developers"),
};
export default function Developers() {
  const example = "/api/v1/research?pool=fixed&start=65934719&end=65934720";
  return (
    <article className="wrap work guide">
      <div className="eyebrow">
        <span className="disc" /> TaskPurse / Developer guide
      </div>
      <h1>Trace a pool balance change.</h1>
      <p>
        Research reads historical Stellar mainnet data. Payments use test
        networks.
      </p>
      <a href="#transfers" className="out">
        Check a testnet transfer ↓
      </a>
      <p>
        Nightshift reads the public USDC movements of a Blend pool on Stellar.
        It compares successful contract events with changes to the pool’s USDC
        balance. The read takes no wallet, signature or API key.
      </p>
      <div className="sources">
        <a className="button" href={example}>
          Open example JSON ↗
        </a>
        <a className="out" href="/api/openapi.json">
          OpenAPI schema ↗
        </a>
      </div>
      <h2>What can the ledger tell me?</h2>
      <p>
        Count withdrawal positions separately from receiving addresses. A
        position can pay many addresses. Neither count identifies individual
        people.
      </p>
      <code className="call">GET {example}</code>
      <p>
        Set <b>pool</b> to <b>fixed</b> or <b>yieldblox</b>. Choose one to eight
        consecutive ledgers. Include the start and exclude the end. A completed
        public read can be reused for 15 minutes.
      </p>
      <p>
        <b>cash_delta</b> is a seven-decimal USDC string. Positive means more
        cash held by the pool. A lender’s withdrawal limit depends on other
        factors. Check <b>unmatched_transactions</b> even if residuals sum to
        zero.
      </p>
      <div className="sources">
        <Link href="/research" className="out">
          Run Nightshift →
        </Link>
        <a
          className="out"
          href="https://developers.stellar.org/docs/data/apis/rpc/api-reference/methods/getLedgers"
        >
          Stellar RPC ↗
        </a>
        <a
          className="out"
          href="https://github.com/blend-capital/blend-utils/blob/main/mainnet.contracts.json"
        >
          Pool contracts ↗
        </a>
      </div>
      <h2>Did the same position keep withdrawing?</h2>
      <p>
        Try YieldBlox over eight ledgers plus sixteen more. Look for a repeat
        withdrawal of 1.0804561 USDC at ledger 65943651. Compare the transaction
        hash across runs. The check time can change.
      </p>
      <ExampleCommand />
      <p>
        Send a pool, a starting range and up to sixteen additional ledgers per
        free web request. The local MCP tool can follow up to 32. The starting
        range must have one withdrawal position. The response counts gross
        withdrawals after that range and separates the original position from
        all others.
      </p>
      <code className="call">
        POST /api/v1/follow{"\n"}
        {JSON.stringify({
          pool: "fixed",
          start: 65934719,
          end: 65934720,
          follow: 16,
        })}
      </code>
      <Link href="/research?case=exits" className="out">
        Open the withdrawal case →
      </Link>
      <h2 id="budget">Save a private budget preview</h2>
      <p>
        POST /api/v1/previews with the header <code>X-TaskPurse: preview</code>.
        Higher priority runs first. Both jobs use the same price. The per-job
        cap includes forwarding fees. Amounts are in millionths of USDC.
      </p>
      <p>
        Keep the returned cookie private and send it with GET
        /api/v1/previews/latest. A 403 means the header is missing or incorrect.
        A 404 means this session has no saved preview. Previews can expire when
        the service sleeps.
      </p>
      <h2 id="agent">Can my agent check this?</h2>
      <p>
        Yes. From a local checkout, use the command below with a client that
        supports MCP over stdio. Replace the example path with the absolute path
        to the api directory. The tools read Stellar directly without the site,
        a database or a wallet.
      </p>
      <code className="call">
        uv --directory /absolute/path/to/taskpurse/api run --frozen --isolated
        --group agent python -m taskpurse_mcp
      </code>
      <p>
        Ask your agent to call <b>taskpurse_check_pool</b> with pool yieldblox,
        start 65943628 and count 8. Then call <b>taskpurse_follow_position</b>{" "}
        with the same inputs and follow 24. Compare the first repeat ledger,
        amount and content hash to the recorded run. Allow two minutes for a
        cold read.
      </p>
      <Link href="/run" className="out">
        Check the testnet run →
      </Link>
      <h2>How much can an agent spend here?</h2>
      <p>
        Zero. The web app runs read-only investigations and budget previews.
        Compare two research prices and assign priority. The planner uses Base
        funds first and includes the current Circle sandbox forwarding fee in
        the Stellar shortfall. A preview cannot become a transfer.
      </p>
      <p>
        Price and fee fields ending in <b>_micro</b> are millionths of a test
        USDC. Fields ending in <b>_units</b> for Stellar use ten-millionths. The
        quote excludes gas. Saved previews use an HTTP-only browser cookie.
      </p>
      <Link href="/#budget" className="out">
        Compare two jobs →
      </Link>
      <h2>How can I verify a past payment?</h2>
      <p>
        The recorded run reads the signed code upload, deployment, deposit and
        dispatch from Stellar Testnet history. It rebuilds the transaction
        result hash from the six public contract events. That check works even
        if the live contract state has since been archived. It still needs
        Horizon, Circle and Base Sepolia to agree.
      </p>
      <code className="call">GET /api/v1/run</code>
      <p>
        A verified mint shows the buyer received the credit. A separate payment
        needs a finalized USDC transfer with the authorization nonce for this
        specific job. The research content can be checked independently.
      </p>
      <a href="/api/v1/run" className="out">
        Inspect the recorded run ↗
      </a>
      <code className="call">GET /api/v1/run/research</code>
      <p>
        Compare <b>content_sha256</b> with <b>recorded_content_sha256</b> from
        the locally recovered order. The API returns <b>matches_delivery</b> for
        the comparison. The digest covers the question, position, matches and
        pages, excluding each page’s local read time. Neither chain attests to
        delivery.
      </p>
      <h2>What’s deployed on Stellar?</h2>
      <p>
        The fixed-cap treasury runs on Stellar Testnet. Inspect its deployment,
        Wasm hash, expiration, balance and allowance. The API reads each value
        afresh and returns HTTP 503 if it cannot verify the deployment.
      </p>
      <a className="out" href="/api/v1/treasury">
        Read the treasury JSON ↗
      </a>
      <h2 id="transfers">How do I check a delayed transfer?</h2>
      <p>
        Use the original burn hash on Stellar Testnet. The checker matches the
        CCTP message to a finalized Base Sepolia receipt and checks the USDC
        credit. It cannot establish delivery by a seller.
      </p>
      <code className="call">
        POST /api/v1/transfers/check{"\n"}
        {JSON.stringify({ burn: "recorded" })}
      </code>
      <p>
        Pass <b>recorded</b> alone for the original Nightshift instructions. For
        your own transfer, supply the 64-character Stellar hash as <b>burn</b>.
        Add <b>recipient</b>, <b>credit_usdc</b> or <b>max_debit_usdc</b> to
        compare the Base address, exact net credit or total debit including
        fees. Amounts are decimal strings with up to six decimal places. The
        read-only MCP tool <b>taskpurse_check_transfer</b> takes the same
        inputs.
      </p>
      <p>
        Check <b>status</b> even after HTTP 200. A <b>confirmed</b> result means
        the finalized credit matches any supplied instructions. An{" "}
        <b>exception</b> means the credit finalized with differences. All other
        results leave the credit unverified. Inspect <b>stage</b> and{" "}
        <b>guidance</b> before rechecking the same hash. Use <b>retryable</b>{" "}
        only for reads.
      </p>
      <code className="call">GET /api/v1/transfers/&#123;burn&#125;</code>
      <p>
        The original GET returns the verified transfer in millionths of a USDC.
        Use the POST above for a detailed status.
      </p>
      <Link href="/verify" className="out">
        Check a transfer →
      </Link>
      <h2>What happens when a source is missing?</h2>
      <p>
        HTTP 409 means the data is incomplete or conflicting. With HTTP 503,
        retry after the source recovers. HTTP 422 means the request needs
        correcting. Wait for the current request to finish before retrying.
        Archive reads run at most three at a time per service process.
      </p>
    </article>
  );
}
