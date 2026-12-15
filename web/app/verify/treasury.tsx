"use client";

import { useState } from "react";
import { ArrowRight, CheckCircle2 } from "lucide-react";
import type { components } from "../schema";
import { units } from "../amounts";
import s from "./verify.module.css";

type Treasury = components["schemas"]["Treasury"];
const utc = (v: string) =>
  new Date(v).toISOString().slice(0, 19).replace("T", " ") + " UTC";

function reserveDifference(balance: string, floor: string) {
  // Both amounts are seven-place Stellar strings, including any sub-micro remainder.
  const difference =
    BigInt(balance.replace(".", "")) - BigInt(floor.replace(".", ""));
  const absolute = difference < 0n ? -difference : difference;
  const text = absolute.toString().padStart(8, "0");
  return (
    units(text.slice(0, -7) + "." + text.slice(-7)) +
    " test USDC " +
    (difference < 0n ? "below" : "above") +
    " the reserve"
  );
}

function Reserve({ data }: { data: Treasury }) {
  return (
    <div className={s.guard}>
      <strong>
        {data.status === "active"
          ? "Spending controls active"
          : "New dispatches blocked"}
      </strong>
      <p>
        The balance is {reserveDifference(data.balance, data.protected_floor)}.{" "}
        {data.status === "active"
          ? "Each job still needs to pass the contract limits."
          : "The mandate is " + data.status + "."}
      </p>
      <meter
        min="0"
        max={Number(data.cap)}
        value={Number(data.spent)}
        aria-label="Lifetime debit against the spending limit"
      />
      <p>
        {units(data.spent)} of {units(data.cap)} test USDC spent
      </p>
    </div>
  );
}

export default function TreasuryCheck() {
  const [data, set] = useState<Treasury>();
  const [busy, wait] = useState(false);
  const [error, fail] = useState(false);
  async function verify() {
    wait(true);
    fail(false);
    set(undefined);
    try {
      const response = await fetch("/api/v1/treasury", { cache: "no-store" });
      if (!response.ok) throw Error();
      set(await response.json());
    } catch {
      fail(true);
    } finally {
      wait(false);
    }
  }
  return (
    <section id="treasury" className="checkBox treasury">
      <h2>Inspect the TaskPurse treasury</h2>
      <p>
        Compare the deployed code with the fixed-limit build. Read the contract
        and its USDC balance directly from Stellar Testnet.
      </p>
      <button
        type="button"
        className="outline"
        disabled={busy}
        onClick={verify}
      >
        {busy
          ? "Checking the deployment…"
          : data
            ? "Refresh treasury"
            : error
              ? "Retry treasury check"
              : "Check treasury"}{" "}
        <ArrowRight size={17} />
      </button>
      <div role="status" aria-busy={busy}>
        {error && (
          <p className="error">
            Current contract state is unavailable. The testnet can archive older
            entries. Retry this check or{" "}
            <a href="/run" className="jump">
              verify the recorded dispatch
            </a>{" "}
            using Stellar transaction history.
          </p>
        )}
        {data && (
          <div className="verified">
            <div className="eyebrow">
              <CheckCircle2 size={18} />
              Deployment and code matched
            </div>
            <h3>Mandate · {data.status}</h3>
            <Reserve data={data} />
            <div className="row">
              <span>Treasury balance</span>
              <strong>{units(data.balance)} test USDC</strong>
            </div>
            <div className="row">
              <span>Minimum to keep after a transfer</span>
              <strong>{units(data.protected_floor)} test USDC</strong>
            </div>

            <div className="row">
              <span>Unspent messenger approval</span>
              <strong>{units(data.messenger_allowance)} test USDC</strong>
            </div>
            <p className="note">
              Checked {utc(data.checked_at)} · Mandate expiry{" "}
              {utc(data.expires)}. These are separate public reads. A spending
              limit does not establish funding or payment.
            </p>
            <div className="sources">
              <a
                className="out"
                target="_blank"
                rel="noreferrer"
                href={
                  "https://horizon-testnet.stellar.org/transactions/" +
                  data.deployment
                }
              >
                Deployment ledger {data.ledger} ↗
              </a>
              <a
                className="out"
                href="/api/v1/treasury"
                target="_blank"
                rel="noreferrer"
              >
                Read JSON ↗
              </a>
            </div>
            <details>
              <summary>Contract and code hash</summary>
              <p>Stellar Testnet contract</p>
              <code>{data.contract}</code>
              <p>Wasm SHA-256</p>
              <code>{data.wasm_sha256}</code>
            </details>
          </div>
        )}
      </div>
    </section>
  );
}
