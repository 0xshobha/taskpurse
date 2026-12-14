import Link from "next/link";
import { canonical } from "../site";
import { Replay } from "./replay";

export const metadata = {
  title: "Nightshift · A real testnet run",
  description:
    "Recompute a YieldBlox investigation, inspect the TaskPurse treasury and follow one job from Stellar Testnet to Base Sepolia.",
  alternates: canonical("/run"),
};
export default function RunPage() {
  return (
    <article className="wrap work run">
      <div className="eyebrow">
        <span className="disc" /> Nightshift / 14 Dec 2026
      </div>
      <h1>One job across two networks.</h1>
      <p className="dek">
        Two research jobs shared one Stellar budget. Only one could run. See
        what Nightshift found, then check how it paid our own test service on
        Base Sepolia. No wallet needed.
      </p>
      <Replay />
      <section className="runNotes">
        <h2>What would you pay for?</h2>
        <p>
          The ledger data is public. Reconstruct the entire timeline for free
          with the MCP tools, or use eight-ledger reads in the browser. Our test
          seller charges for a saved order and authenticated recovery. The price
          is illustrative. You can check this run without a wallet.
        </p>
        <div className="sources">
          <Link href="/research?case=repeat" className="out">
            Try the free investigation →
          </Link>
          <Link href="/#budget" className="out">
            Compare two jobs →
          </Link>
          <Link href="/verify" className="out">
            Check a different transfer →
          </Link>
        </div>
      </section>
    </article>
  );
}
