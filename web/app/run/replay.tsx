"use client";
import { useEffect, useState } from "react";
import {
  CheckCircle2,
  Clock3,
  RefreshCw,
  ArrowUpRight,
  FileDown,
  ChevronDown,
} from "lucide-react";
import { micro, units } from "../amounts";
import type { components } from "../schema";
import { brief } from "../research/brief";

type Data = components["schemas"];
type Trial = Data["Run"];
type Finding = Data["Reconstruction"];
type Reads = { run: Trial; "run/research": Finding };
const stellar = "https://horizon-testnet.stellar.org/transactions/";
const base = "https://sepolia.basescan.org/tx/";

function usePublic<K extends keyof Reads>(path: K) {
  const [turn, again] = useState(0);
  const [data, save] = useState<Reads[K]>();
  const [failed, fail] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/v1/" + path, { signal: controller.signal, cache: "no-store" })
      .then((r) => {
        if (!r.ok) throw Error();
        return r.json();
      })
      .then((d) => {
        if (!controller.signal.aborted) save(d);
      })
      .catch(() => {
        if (!controller.signal.aborted) fail(true);
      });
    return () => controller.abort();
  }, [path, turn]);
  function refresh() {
    fail(false);
    save(undefined);
    again((t) => t + 1);
  }
  return { data, failed, refresh };
}
function Source({
  href,
  children,
}: {
  href: string;
  children: React.ReactNode;
}) {
  return (
    <a className="out" href={href} target="_blank" rel="noreferrer">
      {children}
      <ArrowUpRight size={15} />
    </a>
  );
}
function Wait({
  failed,
  refresh,
  children,
}: {
  failed: boolean;
  refresh: () => void;
  children: React.ReactNode;
}) {
  return (
    <div className="busy" role="status">
      {failed ? (
        <div>
          <p>
            We couldn’t verify the full record. You can retry without sending
            funds.
          </p>
          <button onClick={refresh}>
            <RefreshCw size={16} /> Try again
          </button>
        </div>
      ) : (
        <>
          <RefreshCw size={16} className="spin" />
          {children}
        </>
      )}
    </div>
  );
}
function Answer() {
  const { data: r, failed, refresh } = usePublic("run/research");
  return (
    <section className="paper runSection">
      <div className="eyebrow">01 / Research · Stellar public data</div>
      <h2>Did the YieldBlox position withdraw again?</h2>
      {!r ? (
        <Wait failed={failed} refresh={refresh}>
          Checking the starting interval and 24 more ledgers…
        </Wait>
      ) : (
        <>
          <p>
            After {r.pages[0].withdrawals} withdrawals in the original interval,
            Nightshift found {r.matches.length} more from the same position.
          </p>
          <div className="net">
            {units(r.distribution.same_position)}{" "}
            <small>USDC withdrawn again</small>
          </div>
          <div className="strip" aria-label="24 subsequent ledgers">
            {r.pages
              .slice(1)
              .flatMap((p) => p.headers)
              .map((h) => {
                const found = r.matches.some((m) => m.ledger === h.sequence);
                return (
                  <span
                    key={h.sequence}
                    className={found ? "hit" : ""}
                    title={
                      "Ledger " + h.sequence + (found ? " · Withdrawal" : "")
                    }
                  />
                );
              })}
          </div>
          <div className="stripLabels">
            <span>{r.question.end}</span>
            <span>24 ledgers</span>
            <span>{r.question.end + 23}</span>
          </div>
          {r.matches.map((m) => (
            <div className="row" key={m.ledger + m.tx + m.amount}>
              <Source
                href={
                  "https://horizon.stellar.org/transactions/" +
                  m.tx +
                  "/effects?limit=200"
                }
              >
                Ledger {m.ledger}
              </Source>
              <strong>{units(m.amount)} USDC</strong>
            </div>
          ))}
          {r.matches_delivery ? (
            <p className="note">
              <strong>Matches the recovered report.</strong> This public read
              covers the same 32 ledgers. A position can serve many people.
            </p>
          ) : (
            <p role="alert">
              The public records differ from the recovered report. Compare both
              hashes before using this result.
            </p>
          )}
          <details className="checksum">
            <summary>
              Reproduce this result <ChevronDown size={16} />
            </summary>
            <p>
              Compare this SHA-256 with an independent MCP read of YieldBlox
              starting at {r.question.start}. Use{" "}
              {r.question.end - r.question.start} baseline ledgers and follow{" "}
              {r.question.follow} more. The hash excludes local read times.
            </p>
            <code>{r.content_sha256}</code>
            {!r.matches_delivery && (
              <>
                Recorded content SHA-256
                <code>{r.recorded_content_sha256}</code>
              </>
            )}
            <a className="out" href="/developers#agent">
              Run the MCP tools →
            </a>
          </details>
          <div className="sources">
            <a className="out" href={brief(r)} download="yieldblox-brief.md">
              Save public research brief <FileDown size={16} />
            </a>
            <Source href="/api/v1/run/research">
              Inspect all four intervals
            </Source>
          </div>
        </>
      )}
    </section>
  );
}
function Funding({ run: r }: { run: Trial }) {
  const floor = Number(r.treasury.protected_floor);
  return (
    <section className="paper runSection">
      <div className="eyebrow">02 / Treasury · Stellar Testnet</div>
      <h2>How much stayed behind?</h2>
      <p>
        The treasury sent {units(r.sent)} of {units(r.initial)} test USDC. It
        had a lifetime limit of {units(r.treasury.cap)}.
      </p>
      <div className="net">
        {units(r.after_dispatch)} <small>test USDC left</small>
      </div>
      <div className="purseTrack" aria-hidden="true">
        <i
          style={{ width: (100 * Number(r.sent)) / Number(r.initial) + "%" }}
        />
        <i style={{ width: (100 * floor) / Number(r.initial) + "%" }} />
      </div>
      <div className="stripLabels">
        <span>Sent · {units(r.sent)}</span>
        <span>Reserve · {units(r.treasury.protected_floor)}</span>
      </div>
      <div className="row">
        <Source href={stellar + r.deposit}>Owner deposit</Source>
        <strong>{units(r.initial)}</strong>
      </div>
      <div className="row">
        <Source href={stellar + r.dispatch}>Agent dispatch</Source>
        <strong>−{units(r.sent)}</strong>
      </div>
      <p className="note">
        The Fixed V2 request exceeded the remaining allowance. The figure above
        is the balance immediately after dispatch.
      </p>
      <details className="checksum">
        <summary>
          Verify the Stellar events <ChevronDown size={16} />
        </summary>
        <p>
          All six events, including the remaining balance and job ID, match the
          hash in Stellar’s transaction result. The owner’s signed code upload
          also matches the deployed contract.
        </p>
        Event commitment
        <code>{r.event_commitment}</code>
        Wasm SHA-256
        <code>{r.treasury.wasm_sha256}</code>
        <Source href={stellar + r.wasm_upload}>Signed code upload</Source>
      </details>
      <div className="sources">
        <Source href={stellar + r.treasury.deployment}>
          Treasury deployment
        </Source>
        <a className="out" href="/verify#treasury">
          Check current balance →
        </a>
      </div>
    </section>
  );
}
function Credit({ run: r, refresh }: { run: Trial; refresh: () => void }) {
  return (
    <section className="paper runSection credit">
      <div className="eyebrow">03 / Transfer · Base Sepolia</div>
      <h2>
        {r.mint ? (
          <>
            <CheckCircle2 size={23} /> {micro(r.mint.net_micro)} test USDC
            arrived
          </>
        ) : (
          <>
            <Clock3 size={23} /> Waiting for Base finality
          </>
        )}
      </h2>
      {r.mint ? (
        <p>
          Circle forwarding cost {micro(r.mint.fee_micro)} test USDC. The
          message, recipient and net credit match the signed Stellar dispatch.
        </p>
      ) : (
        <p>
          The agent cannot spend this credit until the mint block is finalized.
          Rechecking never sends another payment.
        </p>
      )}
      <div className="row">
        <Source href={base + r.mint_hash}>Mint block</Source>
        <strong>{r.mint_block ?? "Unavailable"}</strong>
      </div>
      <div className="row">
        <span>Finalized through</span>
        <strong>{r.finalized_block}</strong>
      </div>
      <p className="note">
        The agent also paid {units(r.dispatch_fee_xlm)} test XLM for the Stellar
        dispatch. The USDC forwarding fee is already included in the debit
        above.
      </p>
      <div className="sources">
        <button className="outline" onClick={refresh}>
          <RefreshCw size={16} />
          Check again
        </button>
        <Source href="/api/v1/run">Verification JSON</Source>
        <a className="out" href="/verify#nightshift">
          Compare transfer instructions →
        </a>
      </div>
    </section>
  );
}
function Purchase({ run: r, refresh }: { run: Trial; refresh: () => void }) {
  const sale = r.settlement;
  // This section mounts after the public replay has finished loading.
  useEffect(() => {
    if (window.location.hash === "#order")
      document.getElementById("order")?.scrollIntoView({ block: "center" });
  }, []);
  return (
    <section className="paper runSection sale" id="order">
      <div className="eyebrow">04 / Purchase · x402</div>
      <h2>
        {sale ? (
          <>
            <CheckCircle2 size={23} /> {micro(sale.amount_micro)} test USDC paid
          </>
        ) : (
          <>
            <Clock3 size={23} />{" "}
            {r.settlement_block
              ? "Payment awaiting finality"
              : "Payment unverified"}
          </>
        )}
      </h2>
      <p>
        {sale
          ? "The buyer paid our own research service with the credit from step 3. The authorization matches this job, seller and price."
          : "This read could not verify a finalized payment yet. A retry only checks the public records."}
      </p>
      <div className="row">
        <Source href={base + r.settlement_hash}>Payment block</Source>
        <strong>{r.settlement_block ?? "Unavailable"}</strong>
      </div>
      {!sale && (
        <div className="row">
          <button className="outline" onClick={refresh}>
            <RefreshCw size={16} /> Recheck payment
          </button>
          <span>Finalized through {r.finalized_block}</span>
        </div>
      )}
      {sale && (
        <>
          <div className="row">
            <span>Total USDC drawn, including fee</span>
            <strong>{units(r.sent)}</strong>
          </div>
          <details className="checksum">
            <summary>
              Check the order <ChevronDown size={16} />
            </summary>
            <p>
              TaskPurse derives the payment nonce from the job, question,
              network, token, service, buyer, seller and price. The Base receipt
              must contain the same nonce and transfer.
            </p>
            Job
            <code>{r.job}</code>
            Question
            <code>{r.scope}</code>
            Buyer
            <code>{sale.buyer}</code>
            First-party seller
            <code>{sale.seller}</code>
            Authorization nonce
            <code>{sale.nonce}</code>
          </details>
        </>
      )}
      <p className="note">
        {sale ? (
          <>
            <strong>Recovered without a second charge.</strong> We restarted the
            seller with payments disabled. A fresh buyer process authenticated
            and retrieved the original order. We verified delivery locally. The
            chain verifies the payment.
          </>
        ) : (
          "Both accounts belong to the test operator. Payment and delivery are checked separately."
        )}
      </p>
      <div className="sources">
        <Source href={base + r.settlement_hash}>View on BaseScan</Source>
      </div>
    </section>
  );
}
export function Replay() {
  const { data, failed, refresh } = usePublic("run");
  return (
    <div className="runGrid">
      <Answer />
      {data ? (
        <>
          <Funding run={data} />
          <Credit run={data} refresh={refresh} />
          <Purchase run={data} refresh={refresh} />
        </>
      ) : (
        <section className="paper runSection">
          <div className="eyebrow">02 / Testnet funding</div>
          <Wait failed={failed} refresh={refresh}>
            Checking code, signatures and balances…
          </Wait>
        </section>
      )}
    </div>
  );
}
