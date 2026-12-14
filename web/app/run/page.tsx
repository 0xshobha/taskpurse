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
        Nightshift followed a withdrawal on Stellar. The research service quoted
        in USDC on Base. See the finding first, then check what the agent spent.
      </p>
      <Replay />
      <section className="runNotes">
        <h2>What would you pay for?</h2>
        <p>
          The underlying data is public. You can check two eight-ledger
          intervals for free and read the final eight separately. Our own test
          seller offers a single saved timeline and authenticated recovery. The
          test price is illustrative. This replay uses no wallet.
        </p>
        <div className="sources">
          <Link href="/research?case=repeat" className="out">
            Try the free investigation →
          </Link>
          <Link href="/#budget" className="out">
            Compare two budgets →
          </Link>
          <Link href="/verify" className="out">
            Check a different transfer →
          </Link>
        </div>
      </section>
    </article>
  );
}
