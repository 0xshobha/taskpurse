import { ShieldCheck } from "lucide-react";
import { canonical } from "../site";
import Checker from "./checker";
import TreasuryCheck from "./treasury";
import s from "./verify.module.css";

export const metadata = {
  title: "Verify a Stellar Testnet transfer",
  description:
    "Check a Circle CCTP transfer from Stellar Testnet to Base Sepolia. Compare the final USDC credit, fees and recipient against your instructions.",
  alternates: canonical("/verify"),
};

export default function Verify() {
  return (
    <article className={"wrap work " + s.page}>
      <div className={s.kicker}>
        <div className="eyebrow">
          <span className="disc" /> Transfer check
        </div>
        <span>
          <ShieldCheck size={16} /> Read only · No wallet
        </span>
      </div>
      <h1>Did the USDC arrive?</h1>
      <p className={s.intro}>
        Trace a transfer from Stellar Testnet to Base Sepolia and see what
        reached the buyer after fees.
      </p>
      <Checker />
      <div className={s.more}>
        <TreasuryCheck />
        <section className={s.explainer}>
          <h2>What counts as a match?</h2>
          <p>
            The Stellar debit must match the Circle message. A finalized Base
            block must show the same message, recipient and exact USDC credit.
            Seller payment and delivery need separate checks.
          </p>
          <p>
            Other burns need recent Stellar RPC and Horizon records. For
            Nightshift, we can also verify the saved contract events against the
            transaction result on Horizon. Missing history leaves the check
            open.
          </p>
          <div className="sources">
            <a href="/developers#transfers" className="out">
              Use the API or MCP →
            </a>
            <a
              href="https://developers.stellar.org/docs/tokens/cross-chain-transfers"
              className="out"
            >
              Stellar CCTP guide ↗
            </a>
          </div>
        </section>
      </div>
    </article>
  );
}
