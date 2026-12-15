import { useState } from "react";
import {
  AlertTriangle,
  ArrowUpRight,
  Check,
  CheckCircle2,
  ChevronDown,
  CircleDashed,
  Copy,
  LoaderCircle,
  RefreshCw,
} from "lucide-react";

import { displayUsdc, labels, short, type Entry, type Review } from "./review";
import s from "./verify.module.css";

function Identifier({ name, value }: { name: string; value: string }) {
  const [status, set] = useState("");
  return (
    <div className={s.id}>
      <button
        type="button"
        aria-label={"Copy " + name}
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(value);
            set("Copied");
          } catch {
            set("Select the text below to copy");
          }
        }}
      >
        {name}
        <Copy size={14} />
      </button>
      <span role="status">{status}</span>
      <code>{value}</code>
    </div>
  );
}

const steps = [
  ["stellar", "Stellar Testnet", "Find the USDC burn and debit."],
  ["circle", "Circle CCTP", "Match the message and fee."],
  ["base", "Base Sepolia", "Confirm the final credit and recipient."],
] as const;

function Route({ data }: { data?: Review }) {
  const c = data?.credit;
  const values = c && [c.debit_usdc, c.fee_usdc, c.credit_usdc];
  const captions = data && [
    data.ledger ? "Ledger " + data.ledger : "Stellar history",
    c
      ? c.route === "forward"
        ? "Forwarding fee"
        : "Direct relay fee"
      : "Message record",
    c
      ? "Block " + c.block
      : data.mint
        ? "Mint transaction"
        : "No mint hash checked",
  ];
  const links = data && [data.stellar_url, data.circle_url, data.base_url];
  const at = steps.findIndex(([key]) => key === data?.stage);
  return (
    <ol className={s.rail}>
      {steps.map(([key, name, hint], index) => {
        const url = links?.[index];
        const reached = !!data && (data.stage === "complete" || index <= at);
        return (
          <li key={key} data-verified={!!c} data-current={at === index}>
            <span className={s.node} aria-hidden="true">
              {c ? <Check size={16} /> : "0" + (index + 1)}
            </span>
            <div>
              <strong>{name}</strong>
              {reached && url ? (
                <a target="_blank" rel="noreferrer" href={url}>
                  {captions?.[index]} <ArrowUpRight size={14} />
                </a>
              ) : (
                <span>
                  {!data ? hint : reached ? captions?.[index] : "Not checked"}
                </span>
              )}
            </div>
            {values && (
              <b>
                {index === 1 && values[1] !== "0.000000" ? "−" : ""}
                {displayUsdc(values[index])}
              </b>
            )}
          </li>
        );
      })}
    </ol>
  );
}

export function Compare({ data }: { data: Review }) {
  const c = data.credit;
  const input = data.instructions;
  if (!c) return null;
  const rows = [
    ["recipient", "Recipient", input.recipient, c.recipient],
    ["credit", "Net credit", input.credit_usdc, c.credit_usdc],
    ["debit", "Total debit", input.max_debit_usdc, c.debit_usdc],
  ] as const;
  if (!rows.some((r) => r[2])) return null;
  return (
    <section className={s.comparison}>
      <h3>Instruction check</h3>
      {rows.map(([key, name, want, actual]) => {
        if (!want) return null;
        const different = data.differences.includes(key);
        return (
          <div key={key} data-different={different}>
            <strong>{name}</strong>
            <span>
              {different ? (
                <>
                  <AlertTriangle size={14} /> Differs
                </>
              ) : (
                <>
                  <Check size={15} />{" "}
                  {key === "debit" ? "Within limit" : "Matches"}
                </>
              )}
            </span>
            <p>
              {key === "debit"
                ? displayUsdc(actual) +
                  " of " +
                  displayUsdc(want) +
                  " test USDC"
                : "Expected " +
                  (key === "recipient" ? want : displayUsdc(want))}
            </p>
            {different && key !== "debit" && (
              <p>Actual {key === "recipient" ? actual : displayUsdc(actual)}</p>
            )}
          </div>
        );
      })}
    </section>
  );
}

function Evidence({ data }: { data: Review }) {
  const c = data.credit;
  return (
    <>
      {c && (
        <div className={s.recipient}>
          <span>Base recipient</span>
          <code>{c.recipient}</code>
        </div>
      )}
      <details className={s.details}>
        <summary>
          {c ? "Message nonce and identifiers" : "Transfer identifiers"}{" "}
          <ChevronDown size={17} />
        </summary>
        <Identifier name="Stellar burn hash" value={data.instructions.burn} />
        {data.mint && <Identifier name="Base transaction" value={data.mint} />}
        {c && (
          <>
            <Identifier name="Message nonce" value={c.message_nonce} />
            <Identifier name="Stellar depositor" value={c.depositor} />
            <p>Fee limit · {displayUsdc(c.fee_limit_usdc)} test USDC</p>
          </>
        )}
        <p>
          {data.recorded
            ? "The recorded transfer uses the saved event proof and Horizon."
            : "This lookup requires recent Stellar RPC and Horizon records."}
        </p>
      </details>
    </>
  );
}

function Result({ data }: { data: Review }) {
  const c = data.credit;
  const ok = data.status === "confirmed";
  return (
    <>
      <div
        className={s.verdict}
        data-tone={ok ? "ok" : data.retryable ? "wait" : "review"}
      >
        {ok ? (
          <CheckCircle2 size={18} />
        ) : data.retryable ? (
          <CircleDashed size={18} />
        ) : (
          <AlertTriangle size={18} />
        )}
        {ok ? "Public testnet records matched" : labels[data.status]}
      </div>
      {c && (
        <h2>
          {displayUsdc(c.credit_usdc)} <span>test USDC arrived</span>
        </h2>
      )}
      <p>{data.guidance}</p>
      <Route data={data} />
      <Evidence data={data} />
      <div className={s.timestamp}>
        Checked{" "}
        {new Date(data.checked_at).toISOString().slice(0, 19).replace("T", " ")}{" "}
        UTC
      </div>
      {data.recorded && (
        <div className={s.related}>
          {data.job && (
            <div className={s.job}>
              <strong>YieldBlox research · Nightshift</strong>
              <code>Job {data.job}</code>
            </div>
          )}
          <a className={s.follow} href="/run#order">
            Check the seller payment <ArrowUpRight size={17} />
          </a>
          <a className={s.follow} href="#treasury">
            Inspect the reserve ↓
          </a>
        </div>
      )}
    </>
  );
}

export function Inspector({
  entry,
  checking,
  stopped,
}: {
  entry?: Entry;
  checking: boolean;
  stopped: boolean;
}) {
  const data = entry?.report;
  return (
    <section className={s.inspector} aria-label="Transfer evidence">
      {!entry ? (
        <>
          <div className={s.railHead}>
            <span>Transfer route</span>
            <span>Testnet</span>
          </div>
          <Route />
          <p className={s.scope}>
            Each check reads public records. It can’t sign a payment or resend a
            transfer.
          </p>
        </>
      ) : (
        <>
          <div className={s.railHead}>
            <span>
              {data?.recorded || entry.input.burn === "recorded"
                ? "Nightshift"
                : "Stellar burn"}
            </span>
            <span>
              {entry.input.burn === "recorded"
                ? "14 Dec 2026"
                : short(entry.input.burn)}
            </span>
          </div>
          {checking && (
            <div className={s.verdict}>
              <LoaderCircle size={18} className={s.spinner} />{" "}
              {data
                ? "Refreshing the previous read…"
                : "Reading public records…"}
            </div>
          )}
          {data ? (
            <Result key={data.checked_at} data={data} />
          ) : (
            <>
              {!checking && (
                <div className={s.verdict}>
                  {entry.error ? (
                    <>
                      <RefreshCw size={17} /> Check interrupted
                    </>
                  ) : stopped ? (
                    "Check stopped"
                  ) : (
                    "In the queue"
                  )}
                </div>
              )}
              {entry.error && <p>{entry.error}</p>}
              <Route />
            </>
          )}
        </>
      )}
    </section>
  );
}
