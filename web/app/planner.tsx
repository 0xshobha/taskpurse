"use client";
import Link from "next/link";
import {
  ArrowRight,
  SlidersHorizontal,
  ShieldCheck,
  ChevronDown,
} from "lucide-react";
import { useRef, useState } from "react";
import { Model } from "./model";
import type { components } from "./schema";
import { micro, priceInput } from "./amounts";
type Preview = components["schemas"]["Preview"];
type Inputs = components["schemas"]["Inputs"];
const defaults = {
  stellar_micro: "1.3",
  base_micro: "0.1",
  price_micro: "0.6",
  cap_micro: "0.8",
  max_fee_micro: "0.06",
  floor_micro: "0.4",
};
const titles = {
  stellar_micro: "Stellar balance",
  base_micro: "Base balance",
  price_micro: "Price per job",
  cap_micro: "Limit per job",
  max_fee_micro: "Max forwarding fee",
  floor_micro: "Protected reserve",
};
type Key = keyof typeof titles;
const fields = Object.keys(defaults) as Key[];
const scopes = { fixed: "Fixed V2", yieldblox: "YieldBlox V2" };
function toNumber(s: string) {
  try {
    return priceInput(s);
  } catch {
    return 0;
  }
}
export function Planner() {
  const [amounts, edit] = useState(defaults);
  const [first, choose] = useState<Inputs["first"]>("fixed");
  const [busy, wait] = useState(false);
  const [result, set] = useState<Preview>();
  const [error, fail] = useState("");
  const [history, prior] = useState(false);
  const state = useRef(0);
  function reset() {
    state.current++;
    wait(false);
    set(undefined);
    fail("");
    prior(false);
  }
  const balance = toNumber(amounts.stellar_micro);
  const reserve = toNumber(amounts.floor_micro);
  const proportion = Math.min(1, reserve / Math.max(1, balance));
  const needed = Math.max(
    0,
    toNumber(amounts.price_micro) - toNumber(amounts.base_micro),
  );
  const job = Math.min(1, needed / Math.max(balance, 1));
  const change = (key: Key, value: string) => {
    reset();
    edit({ ...amounts, [key]: value });
  };
  const free = Math.max(0, balance - reserve);
  async function run(saved: boolean) {
    reset();
    const id = state.current;
    wait(true);
    try {
      const parameters = saved
        ? undefined
        : {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "X-TaskPurse": "preview",
            },
            body: JSON.stringify({
              ...Object.fromEntries(
                fields.map((k) => [k, priceInput(amounts[k])]),
              ),
              max_fee_bps: 1200,
              first,
            }),
          };
      const response = await fetch(
        "/api/v1/previews" + (saved ? "/latest" : ""),
        { ...parameters, cache: "no-store" },
      );
      const data = await response.json();
      if (!response.ok)
        throw new Error(
          typeof data.detail === "string"
            ? data.detail
            : "Check the amounts and try again.",
        );
      if (id !== state.current) return;
      const p: Preview = data;
      if (saved) {
        const a = { ...defaults };
        for (const k of fields) a[k] = micro(p.inputs[k]).replaceAll(",", "");
        choose(p.inputs.first);
        edit(a);
      }
      prior(saved);
      set(p);
    } catch (e) {
      if (id === state.current)
        fail(
          e instanceof Error ? e.message : "Preview unavailable. Try again.",
        );
    } finally {
      if (id === state.current) wait(false);
    }
  }
  return (
    <>
      <section className="wrap hero">
        <div className="intro">
          <div className="eyebrow">
            <span className="disc" /> Agent budgets on Stellar
          </div>
          <h1>
            Give your agent
            <br />a <em>spending limit.</em>
          </h1>
          <p>
            Let Nightshift investigate a pool, compare the cost of deeper
            research, and show what stays in reserve.
          </p>
          <div className="ctas">
            <Link className="button" href="/research">
              Run free research <ArrowRight size={19} />
            </Link>
            <Link className="textLink" href="/run">
              See the testnet run <ArrowRight size={16} />
            </Link>
          </div>
          <div className="slider">
            <div>
              <label htmlFor="reserve">Protected reserve</label>
              <output htmlFor="reserve">{micro(reserve)} USDC</output>
            </div>
            <input
              type="range"
              aria-valuetext={micro(reserve) + " USDC protected"}
              id="reserve"
              min={0}
              step={1}
              max={balance}
              value={Math.min(reserve, balance)}
              onChange={(e) =>
                change(
                  "floor_micro",
                  micro(Number(e.target.value)).replaceAll(",", ""),
                )
              }
              style={{
                background:
                  "linear-gradient(to right,var(--blue) " +
                  proportion * 100 +
                  "%,#cbd4db " +
                  proportion * 100 +
                  "%)",
              }}
            />
            <div>
              <span>Example · {micro(balance)} USDC on Stellar</span>
              <a href="#budget" className="jump">
                {micro(free)} available ↓
              </a>
            </div>
            <div className="need" aria-live="polite">
              <span>
                First job needs {micro(needed)} USDC on Stellar before fees.
              </span>
              {needed > free && (
                <strong>{micro(needed - free)} USDC short</strong>
              )}
            </div>
          </div>
        </div>
        <figure className="visual">
          <Model floor={proportion} job={job} />
          <figcaption>
            <span>
              <i />
              Stellar needed before fees
            </span>
            <span>
              <i />
              Reserve stop
            </span>
            <span>Preview only · No funds move</span>
          </figcaption>
        </figure>
      </section>
      <section id="budget" className="benchSection">
        <div className="wrap">
          <div className="eyebrow">
            <SlidersHorizontal size={17} /> Budget preview
          </div>
          <h2>Two jobs. One purse.</h2>
          <p>
            Choose which pool to investigate first. Try your own service prices
            in test USDC. TaskPurse checks the current Circle forwarding fee
            when a transfer would be needed.
          </p>
          <div className="comparison">
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void run(false);
              }}
            >
              <div className="moneyGrid">
                {fields.map((k) => (
                  <label key={k}>
                    {titles[k]}
                    <input
                      required
                      inputMode="decimal"
                      value={amounts[k]}
                      onChange={(e) => change(k, e.target.value)}
                      maxLength={11}
                    />
                  </label>
                ))}
              </div>
              <label>
                First priority
                <select
                  value={first}
                  onChange={(e) => {
                    reset();
                    choose(e.target.value === "fixed" ? "fixed" : "yieldblox");
                  }}
                >
                  <option value="fixed">Fixed V2 research</option>
                  <option value="yieldblox">YieldBlox V2 research</option>
                </select>
              </label>
              <div className="ctas">
                <button type="submit" disabled={busy} className="button">
                  {busy ? "Checking…" : "Compare jobs"} <ArrowRight size={18} />
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => run(true)}
                  className="textLink"
                >
                  Last preview
                </button>
              </div>
              <p className="note">
                This browser can recall the last estimate for up to a day. A
                demo restart can clear it. No signatures or payments.
              </p>
            </form>
            <div className="allocation" aria-live="polite" aria-busy={busy}>
              <div className="eyebrow">
                <ShieldCheck size={19} />{" "}
                {history ? "Saved comparison" : "Stellar balance"}
              </div>
              <h3>
                {micro(result ? result.remaining_stellar_units / 10 : balance)}{" "}
                <small>test USDC</small>
              </h3>
              <p>
                {result ? "After projected allocations" : "Before allocations"}{" "}
                · {micro(reserve)} protected
              </p>
              <div className="meter" aria-hidden="true">
                <i
                  style={{
                    width:
                      (((result
                        ? result.remaining_stellar_units / 10
                        : balance) -
                        reserve) /
                        Math.max(1, balance)) *
                        100 +
                      "%",
                  }}
                />
                <b style={{ width: proportion * 100 + "%" }} />
              </div>
              {error && (
                <p role="alert" className="error">
                  {error}
                </p>
              )}
              {result ? (
                <>
                  <p className="stamp">
                    {new Date(result.created_at)
                      .toISOString()
                      .replace("T", " ")
                      .slice(0, 19)}{" "}
                    UTC ·{" "}
                    {result.forward_fee_micro === null
                      ? "Base balance sufficient"
                      : "Forwarding quote " + micro(result.forward_fee_micro)}
                  </p>
                  {result.decisions.map((d) => (
                    <div key={d.scope} className="job">
                      <div>
                        <strong>
                          {d.priority === 2 ? "01" : "02"} /{" "}
                          {d.scope === "fixed"
                            ? scopes.fixed
                            : scopes.yieldblox}
                        </strong>
                        <b>{d.reason || d.route}</b>
                      </div>
                      <p>
                        {d.route === "Declined"
                          ? "Declined · No allocation"
                          : micro(d.gross_stellar_units / 10) +
                            " from Stellar including " +
                            micro(d.fee_micro) +
                            " forwarding · " +
                            micro(d.base_micro) +
                            " from Base"}
                      </p>
                    </div>
                  ))}
                  <p className="stamp">
                    Remaining on Base · {micro(result.remaining_base_micro)}{" "}
                    test USDC
                  </p>
                </>
              ) : (
                <p className="explain">
                  Compare jobs to see which fits. The higher priority job gets
                  first use of the Base balance. The reserve stays on Stellar.
                </p>
              )}
              <details>
                <summary>
                  How fees are counted <ChevronDown size={17} />
                </summary>
                <p>
                  Prices are illustrative. The forwarding fee must fit your fee
                  limit and stay within 12% of the shortfall. Network gas is
                  separate. A direct relay needs its own gas budget and is
                  excluded here. No seller is contacted.
                </p>
              </details>
            </div>
          </div>
        </div>
      </section>
    </>
  );
}
