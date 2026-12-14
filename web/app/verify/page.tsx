import { canonical } from "../site";
import Checker from "./checker";
import TreasuryCheck from "./treasury";
export const metadata = {
  title: "Verify a Stellar Testnet transfer",
  description:
    "Match a recent Circle CCTP burn from Stellar Testnet with an attestation and a finalized Base Sepolia mint.",
  alternates: canonical("/verify"),
};
export default function Verify() {
  return (
    <article className="wrap work guide">
      <div className="eyebrow">
        <span className="disc" />
        Testnet / Transfer check
      </div>
      <h1>Did the transfer arrive?</h1>
      <p>
        Enter a recent public Stellar Testnet burn hash. TaskPurse checks the
        Circle message and the USDC credited on Base Sepolia. No wallet is
        needed.
      </p>
      <Checker />
      <TreasuryCheck />
      <h2>What counts as a match?</h2>
      <p>
        The Stellar debit and the CCTP deposit must agree. The destination needs
        a finalized block, a matching message, the right recipient and an exact
        USDC transfer. The fee comes from the same receipt.
      </p>
      <p>
        Coverage depends on recent RPC history. Missing records leave the
        transfer unverified. A retry reads the same public records and never
        resends money.
      </p>
      <a
        href="https://developers.stellar.org/docs/tokens/cross-chain-transfers"
        className="out"
      >
        Stellar CCTP guide ↗
      </a>
    </article>
  );
}
