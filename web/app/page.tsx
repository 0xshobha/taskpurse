import Link from "next/link";
import { ArrowUpRight } from "lucide-react";
import { Planner } from "./planner";
import { canonical } from "./site";
export const metadata = { alternates: canonical("/") };
const schema = {
  "@context": "https://schema.org",
  "@type": "WebApplication",
  name: "TaskPurse",
  applicationCategory: "BusinessApplication",
  operatingSystem: "Web",
  description:
    "Investigate USDC movements on Stellar and preview costs for two research jobs.",
};
export default function Home() {
  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(schema) }}
      />
      <Planner />
      <section className="how" id="how">
        <div className="wrap">
          <div className="eyebrow">
            <span className="disc" /> How it works
          </div>
          <h2>One question before any spend.</h2>
          <div className="steps">
            <div>
              <span>01 / Investigate</span>
              <h3>Start with the free answer.</h3>
              <p>
                Nightshift reads Blend events on Stellar, checks token movements
                against balance changes, and links to each transaction.
              </p>
              <Link href="/research" className="textLink">
                Try the withdrawal case <ArrowUpRight size={16} />
              </Link>
            </div>
            <div>
              <span>02 / Compare</span>
              <h3>See what the fee buys.</h3>
              <p>
                An optional search can add public context. Check the seller’s
                price and the cost of moving funds before deciding if it’s worth
                it.
              </p>
              <Link href="/research?case=inflow" className="textLink">
                Check a repayment <ArrowUpRight size={16} />
              </Link>
            </div>
            <div>
              <span>03 / Allocate</span>
              <h3>Keep the reserve intact.</h3>
              <p>
                Give one job priority. Preview how much each job would use on
                Base and how much would need to come from Stellar. No funds
                move.
              </p>
              <a href="#budget" className="textLink">
                Compare two jobs ↓
              </a>
            </div>
          </div>
        </div>
      </section>
    </>
  );
}
