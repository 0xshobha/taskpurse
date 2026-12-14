"use client";
import { useRef, useState } from "react";
import { ArrowRight, CheckCircle2 } from "lucide-react";
import { micro } from "../amounts";
import type { components } from "../schema";
type Transfer = components["schemas"]["Transfer"];
export default function Checker() {
  const [hash, edit] = useState("");
  const [transfer, show] = useState<Transfer>();
  const [pending, busy] = useState(false);
  const [error, fail] = useState("");
  const turn = useRef(0);
  return (
    <div className="checkBox">
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          const id = ++turn.current;
          fail("");
          busy(true);
          show(undefined);
          try {
            const response = await fetch("/api/v1/transfers/" + hash.trim(), {
              cache: "no-store",
            });
            const body = await response.json();
            if (turn.current !== id) return;
            if (!response.ok)
              fail(
                typeof body.detail === "string"
                  ? body.detail
                  : "Unable to establish a match.",
              );
            else show(body);
          } catch {
            if (turn.current === id)
              fail("Transfer check unavailable. Retry the same hash.");
          } finally {
            if (turn.current === id) busy(false);
          }
        }}
      >
        <label>
          Stellar Testnet transaction hash
          <input
            placeholder="64 hexadecimal characters"
            autoComplete="off"
            pattern="[0-9A-Fa-f]{64}"
            required
            maxLength={64}
            value={hash}
            onChange={(e) => {
              turn.current++;
              edit(e.target.value.trim());
              show(undefined);
              fail("");
              busy(false);
            }}
          />
        </label>
        <button className="button" disabled={pending}>
          {pending
            ? "Checking both networks…"
            : error
              ? "Retry verification"
              : "Verify transfer"}{" "}
          <ArrowRight size={16} />
        </button>
      </form>
      <div role="status">
        {error && <p className="error">{error}</p>}
        {transfer && (
          <div className="verified">
            <div className="eyebrow">
              <CheckCircle2 size={18} /> Public testnet records matched
            </div>
            <h2>{micro(transfer.net_micro)} test USDC arrived</h2>
            <div className="row">
              <span>Stellar debit</span>
              <strong>{micro(transfer.gross_micro)}</strong>
            </div>
            <div className="row">
              <span>
                Fee ·{" "}
                {transfer.route === "forward"
                  ? "Circle forwarding"
                  : "Direct relay"}
              </span>
              <strong>{micro(transfer.fee_micro)}</strong>
            </div>
            <div className="row">
              <span>Base credit</span>
              <strong>{micro(transfer.net_micro)}</strong>
            </div>
            <p className="note">Recipient</p>
            <code>{transfer.recipient}</code>
            <div className="sources">
              <a
                className="out"
                href={
                  "https://stellar.expert/explorer/testnet/tx/" + transfer.burn
                }
                target="_blank"
                rel="noreferrer"
              >
                Ledger {transfer.ledger} ↗
              </a>
              <a
                className="out"
                href={"https://sepolia.basescan.org/tx/" + transfer.minted}
                target="_blank"
                rel="noreferrer"
              >
                Block {transfer.block} ↗
              </a>
            </div>
            <details>
              <summary>Message nonce</summary>
              <code>{transfer.nonce}</code>
            </details>
            <p className="note">
              This verifies a public transfer. It does not establish who
              initiated it or that a research job was delivered.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
