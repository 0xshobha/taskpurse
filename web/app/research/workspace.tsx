"use client";
import { priceInput, units, micro } from "../amounts";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  ArrowUpRight,
  CheckCircle2,
  ChevronDown,
  FileDown,
  LoaderCircle,
  RefreshCw,
  ShieldCheck,
  TriangleAlert,
} from "lucide-react";
import { motion, useReducedMotion } from "motion/react";
import type { components } from "../schema";

type Models = components["schemas"];
type Result = Models["Result"];
type Estimate = Models["Estimate"];
type Comparison = Models["Comparison"];
const cases: {
  id: string;
  title: string;
  start: number;
  date: string;
  pool?: Result["pool"];
  width?: number;
}[] = [
  {
    id: "exits",
    title: "Did 15 withdrawals mean 15 lenders left?",
    start: 65934719,
    date: "11 Dec · 04:54 UTC",
  },
  {
    id: "repeat",
    title: "Did both withdrawals come from one position?",
    pool: "yieldblox",
    start: 65943628,
    width: 8,
    date: "YieldBlox · 11 Dec · 17:16 UTC",
  },
  {
    id: "inflow",
    title: "Did new lenders bring in the cash?",
    start: 65944279,
    date: "11 Dec · 18:11 UTC",
  },
  {
    id: "net",
    title: "Did 62 USDC really leave the pool?",
    start: 65984798,
    date: "14 Dec · 02:28 UTC",
  },
];
type Job = { pool: Result["pool"]; start: number; end: number; title: string };
const newJob = (c: (typeof cases)[number]): Job => ({
  pool: c.pool ?? "fixed",
  start: c.start,
  end: c.start + (c.width ?? 1),
  title: c.title,
});
const pools = { fixed: "Blend Fixed V2", yieldblox: "Blend YieldBlox V2" };
const date = (s: string) =>
  new Date(s).toISOString().replace("T", " ").slice(0, 19) + " UTC";
const short = (s: string) => s.slice(0, 7) + "…" + s.slice(-6);
const pretty = (v: string) =>
  v.replaceAll("_", " ").replace(/^./, (x) => x.toUpperCase());
async function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  const r = await fetch("/api/v1/" + path, { signal, cache: "no-store" });
  const body = await r.json().catch(() => null);
  if (!r.ok || !body)
    throw new Error(
      typeof body?.detail === "string"
        ? body.detail
        : "The service could not be reached. Try again.",
    );
  return body;
}
function LinkOut({
  href,
  children,
}: {
  href: string;
  children: React.ReactNode;
}) {
  return (
    <a className="out" href={href} target="_blank" rel="noreferrer">
      {children}
      <ArrowUpRight size={14} />
    </a>
  );
}

function brief(data: Models["FollowUp"]) {
  const { question: q, distribution: d, position, matches, pages } = data;
  const lines = [
    "# " + pools[q.pool] + " · USDC withdrawals",
    "",
    "The initial " +
      pages[0].withdrawals +
      " withdrawals came from one position. This does not identify the people behind it.",
    "",
    "From ledger " +
      q.end +
      " through " +
      (q.end + q.follow - 1) +
      ", this position accounted for " +
      matches.length +
      " of " +
      d.withdrawals +
      " withdrawals.",
    "",
    "- Original position · " + units(d.same_position) + " USDC",
    "- Other positions · " + units(d.other_positions) + " USDC",
    "- All withdrawals · " + units(d.total) + " USDC",
    "",
    "These are gross withdrawals. They exclude the initial interval and other kinds of pool activity.",
    "",
    "Position " + position,
    "",
    "## Source records",
    "",
    ...pages.map(
      (p, i) =>
        "- " +
        (i ? "Follow-up" : "Baseline") +
        " · [" +
        p.start +
        "–" +
        (p.end - 1) +
        "](https://horizon.stellar.org/ledgers/" +
        p.start +
        ") · checked " +
        date(p.checked_at),
    ),
    "",
    "## Withdrawals after the baseline",
    "",
    ...pages
      .slice(1)
      .flatMap((p) =>
        p.movements.flatMap((m) =>
          m.entries
            .filter(
              (e) =>
                e.action === "withdraw" || e.action === "withdraw_collateral",
            )
            .map(
              (e) =>
                "- [Ledger " +
                m.ledger +
                "](https://horizon.stellar.org/transactions/" +
                m.tx +
                "/effects?limit=200) · " +
                units(e.amount.replace(/^-/, "")) +
                " USDC · " +
                (e.position === position ? "Original position" : e.position),
            ),
        ),
      ),
    "",
  ];
  return (
    "data:text/markdown;charset=utf-8," + encodeURIComponent(lines.join("\n"))
  );
}

function Matches({ data }: { data: Models["FollowUp"] }) {
  const rows = data.matches.map((m, i) => (
    <div className="row" key={i}>
      <LinkOut href={"https://horizon.stellar.org/transactions/" + m.tx}>
        Ledger {m.ledger}
      </LinkOut>
      <strong>{units(m.amount)} USDC</strong>
    </div>
  ));
  return rows.length > 3 ? (
    <details>
      <summary>
        Inspect {rows.length} matching withdrawals <ChevronDown size={16} />
      </summary>
      {rows}
    </details>
  ) : (
    rows
  );
}

function Follow({ baseline }: { baseline: Result }) {
  const [data, set] = useState<Models["FollowUp"]>();
  const [busy, pending] = useState(false);
  const [error, fail] = useState("");
  const { pool, start, end } = baseline;
  async function run() {
    fail("");
    pending(true);
    try {
      const res = await fetch("/api/v1/follow", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ pool, start, end, follow: 16 }),
      });
      const result = await res.json();
      if (!res.ok)
        throw new Error(
          typeof result.detail === "string"
            ? result.detail
            : "Follow-up unavailable. Retry.",
        );
      if (
        result.pages[0].headers.at(-1)?.hash !== baseline.headers.at(-1)?.hash
      )
        throw new Error("The starting records changed. Reload this interval.");
      set(result);
    } catch (e) {
      fail(
        e instanceof Error
          ? e.message
          : "Unable to read the next ledgers. Try again.",
      );
    } finally {
      pending(false);
    }
  }
  return (
    <section className="follow">
      <h3>Did this position withdraw again?</h3>
      {!data && (
        <>
          <p>
            Check the next 16 ledgers for the same position. Both eight-ledger
            reads are free.
          </p>
          <button
            type="button"
            className="outline"
            disabled={busy}
            onClick={run}
          >
            {busy
              ? "Checking both intervals…"
              : error
                ? "Retry follow-up"
                : "Follow this position"}{" "}
            <ArrowRight size={15} />
          </button>
        </>
      )}
      <div role="status" aria-busy={busy}>
        {error && <p className="error">{error}</p>}
        {data && (
          <>
            <p>
              <strong>
                {data.matches.length > 1
                  ? "The original position accounted for " +
                    data.matches.length +
                    " of the next " +
                    data.distribution.withdrawals +
                    " withdrawals."
                  : data.matches.length
                    ? "Yes. The same position withdrew " +
                      units(data.matches[0].amount.replace(/^-/, "")) +
                      " USDC on ledger " +
                      data.matches[0].ledger +
                      " (" +
                      (data.matches[0].ledger - end + 1) +
                      " of 16)."
                    : "No further withdrawal by this position in the next 16 ledgers."}
              </strong>
            </p>
            <div className="track" aria-label="Next 16 ledgers">
              {data.pages
                .slice(1)
                .flatMap((p) => p.headers)
                .map((h) => {
                  const found = data.matches.some(
                    (m) => m.ledger === h.sequence,
                  );
                  return (
                    <span
                      className={found ? "repeat" : ""}
                      key={h.sequence}
                      title={
                        "Ledger " +
                        h.sequence +
                        (found ? " · Withdrawal" : " · No repeat withdrawal")
                      }
                    />
                  );
                })}
            </div>
            <p className="note">
              Ledgers {end}–{end + 15} · {short(data.position)} ·{" "}
              {data.matches.length} repeat{" "}
              {data.matches.length === 1 ? "withdrawal" : "withdrawals"} · 0
              USDC spent
            </p>
            <div className="volume">
              <div>
                <span>Original position</span>
                <b>{units(data.distribution.same_position)} USDC</b>
              </div>
              <div>
                <span>All other positions</span>
                <b>{units(data.distribution.other_positions)} USDC</b>
              </div>
            </div>
            <p className="note">
              Gross withdrawals in the next 16 ledgers. The original interval is
              excluded.
            </p>
            <Matches data={data} />
            <div className="sources">
              <a
                className="out"
                download={"brief-" + pool + "-" + start + ".md"}
                href={brief(data)}
              >
                Save research brief <FileDown size={15} />
              </a>
              <a
                className="out"
                download={
                  "timeline-" + pool + "-" + start + "-" + (end + 16) + ".json"
                }
                href={
                  "data:application/json;charset=utf-8," +
                  encodeURIComponent(JSON.stringify(data, null, 2))
                }
              >
                Export timeline <FileDown size={15} />
              </a>
            </div>
            {end + 24 <= 4294967295 && (
              <a
                className="out"
                href={
                  "/research?pool=" +
                  pool +
                  "&start=" +
                  (end + 16) +
                  "&end=" +
                  (end + 24)
                }
              >
                Read the next eight ledgers free <ArrowRight size={15} />
              </a>
            )}
          </>
        )}
      </div>
    </section>
  );
}

function Report({ r }: { r: Result }) {
  const reduce = useReducedMotion();
  const { headers } = r;
  const quiet = r.status === "quiet";
  const start = headers[0].closed_at;
  const positions = new Set(
    r.movements.flatMap((m) =>
      m.entries
        .filter((e) => e.action.startsWith("withdraw"))
        .map((e) => e.position),
    ),
  );
  return (
    <motion.article
      initial={reduce ? false : { opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.2 }}
      className={r.unmatched_transactions ? "report review" : "report"}
    >
      <div className="seal">
        <span>
          {r.status === "unexplained"
            ? "Review required"
            : quiet
              ? "Range checked"
              : "Balances reconciled"}
        </span>
        <span>{date(start)}</span>
      </div>
      <h2>{r.finding}</h2>
      <div className="label">Change in USDC held by the pool</div>
      <div className="net">
        {!r.cash_delta.startsWith("-") && r.cash_delta !== "0.0000000"
          ? "+"
          : ""}
        {units(r.cash_delta)} <small>USDC</small>
      </div>
      {!!r.withdrawals && (
        <div className="counts">
          <div>
            <b>{r.withdrawals}</b>Withdrawals
          </div>
          <div>
            <b>{r.withdrawal_positions}</b>Source positions
          </div>
          <div>
            <b>{r.recipients}</b>Receiving addresses
          </div>
        </div>
      )}
      {r.actions.map((a) => (
        <div className="row" key={a.action}>
          <span>
            {pretty(a.action)} × {a.count}
          </span>
          <strong>{units(a.amount)}</strong>
        </div>
      ))}
      {r.cash_before !== null && r.cash_after !== null && (
        <div className="row">
          <span>Pool cash</span>
          <strong>
            {units(r.cash_before)} → {units(r.cash_after)}
          </strong>
        </div>
      )}
      <div className="row">
        <span>Unexplained net · {r.unmatched_transactions} unmatched</span>
        <strong>{units(r.residual)} USDC</strong>
      </div>
      <p className="note">
        Pool cash includes funds that may be owed to the backstop. This figure
        does not measure how much a lender can withdraw.
      </p>
      <div className="decision">
        {r.unmatched_transactions ? (
          <TriangleAlert size={20} />
        ) : (
          <CheckCircle2 size={20} />
        )}
        <div>
          <b>
            {r.decision === "free"
              ? "Answered from public records"
              : "Review required"}{" "}
            · 0 USDC spent
          </b>
          <p>
            {r.decision === "free"
              ? "A paid web search would add no ledger evidence."
              : "Some activity needs a closer look. A web search cannot fill this gap."}
          </p>
        </div>
      </div>
      {r.status === "reconciled" && r.withdrawal_positions === 1 && (
        <Follow baseline={r} />
      )}
      <div className="sources">
        <LinkOut href={"https://horizon.stellar.org/ledgers/" + r.start}>
          Range start on Horizon
        </LinkOut>
        {r.movements.length > 0 && (
          <LinkOut
            href={
              "https://stellar.expert/explorer/public/tx/" + r.movements[0].tx
            }
          >
            First transaction
          </LinkOut>
        )}
        <a
          className="out"
          download={["nightshift", r.pool, r.start, r.end].join("-") + ".json"}
          href={
            "data:application/json;charset=utf-8," +
            encodeURIComponent(JSON.stringify(r, null, 2))
          }
        >
          Export JSON <FileDown size={15} />
        </a>
      </div>
      <details>
        <summary>
          Inspect {headers.length} ledger{headers.length !== 1 ? "s" : ""} and{" "}
          {r.movements.length} matching transactions <ChevronDown size={16} />
        </summary>
        <div className="inspect">
          <p>
            Lightsail archive · Horizon headers · Checked {date(r.checked_at)}
          </p>
          <p>
            Range [{r.start}, {r.end}) · End excluded
          </p>
          <p>
            Pool <code>{r.contract}</code>
          </p>
          <p>
            Asset <code>{r.asset}</code>
          </p>
          {[...positions].map(
            (p) =>
              p && (
                <p key={p}>
                  Withdrawal position <code>{p}</code>
                </p>
              ),
          )}
          {headers.map((h) => (
            <p key={h.hash}>
              <LinkOut
                href={"https://horizon.stellar.org/ledgers/" + h.sequence}
              >
                {h.sequence} · {date(h.closed_at)}
              </LinkOut>{" "}
              · {h.transactions} transactions <code>{h.hash}</code>
            </p>
          ))}
          {r.movements.map((m) => (
            <div className="tx" key={m.tx}>
              <LinkOut
                href={"https://horizon.stellar.org/transactions/" + m.tx}
              >
                {short(m.tx)}
              </LinkOut>
              <p>
                {m.entries
                  .map((e) => pretty(e.action) + " " + units(e.amount))
                  .join(" · ")}
              </p>
              <p>
                In {units(m.gross_in)} · Out {units(m.gross_out)} · Transfers{" "}
                {units(m.transfers)} · Balance change {units(m.cash_delta)} ·
                Difference {units(m.residual)}
              </p>
            </div>
          ))}
        </div>
      </details>
    </motion.article>
  );
}

function Analysis({ job }: { job: Job }) {
  const [r, set] = useState<Result>();
  const [err, error] = useState("");
  const [retry, again] = useState(0);
  useEffect(() => {
    const ac = new AbortController();
    get<Result>(
      "research?pool=" + job.pool + "&start=" + job.start + "&end=" + job.end,
      ac.signal,
    )
      .then((v) => {
        if (!ac.signal.aborted) set(v);
      })
      .catch((e) => {
        if (!ac.signal.aborted) error(e.message);
      });
    return () => ac.abort();
  }, [job, retry]);
  return (
    <section className="paper">
      <div className="heading">
        <span className="eyebrow">{pools[job.pool]} / USDC</span>
        <h2 id="result-question" tabIndex={-1}>
          {job.title}
        </h2>
        <span className="note">
          Ledger {job.start}
          {job.end > job.start + 1 ? " – " + (job.end - 1) : ""} · Deterministic
          analysis
        </span>
      </div>
      <div className="sr" role="status">
        {err || r?.finding || "Checking Stellar records"}
      </div>{" "}
      <div>
        {err ? (
          <div className="fault">
            <h3>Unable to verify this interval</h3>
            <p>{err}</p>
            <button
              onClick={() => {
                error("");
                again(retry + 1);
                focusReport();
              }}
            >
              <RefreshCw size={16} />
              Retry
            </button>
          </div>
        ) : !r ? (
          <div className="busy">
            <LoaderCircle className="spin" />
            Checking archive records against Horizon…
          </div>
        ) : (
          <Report r={r} />
        )}
      </div>
    </section>
  );
}

function SearchPrice() {
  const [value, set] = useState<Estimate>();
  const [error, fail] = useState("");
  const [pending, wait] = useState(false);
  const ref = useRef(0);
  const [last, showLast] = useState("");
  function restore() {
    try {
      const v = JSON.parse(sessionStorage.getItem("last-estimate") ?? "null");
      if (
        v &&
        Number.isSafeInteger(v.total_micro) &&
        typeof v.reason === "string"
      ) {
        showLast(
          date(v.checked_at) +
            " · " +
            micro(v.total_micro) +
            " test USDC · " +
            v.reason,
        );
      } else showLast("No previous estimate in this tab.");
    } catch {
      showLast("Previous estimate unavailable.");
    }
  }
  function reset() {
    showLast("");
    ref.current++;
    set(undefined);
    fail("");
    wait(false);
  }
  return (
    <details className="aside">
      <summary>
        Check a search price <ChevronDown size={16} />
      </summary>
      <p>
        Optional FastAF search for December announcements about Blend Fixed.
        Search cannot verify on-chain activity. These are example funds.
      </p>
      <form
        onChange={reset}
        onSubmit={async (e) => {
          e.preventDefault();
          reset();
          const id = ref.current;
          const form = new FormData(e.currentTarget);
          try {
            const base = priceInput(String(form.get("base"))),
              cap = priceInput(String(form.get("cap")));
            wait(true);
            const estimate = await get<Estimate>(
              "search-price?base_micro=" + base + "&cap_micro=" + cap,
            );
            if (id === ref.current) {
              set(estimate);
              try {
                sessionStorage.setItem(
                  "last-estimate",
                  JSON.stringify(estimate),
                );
              } catch {}
            }
          } catch (e) {
            if (id === ref.current)
              fail(e instanceof Error ? e.message : "Cannot verify quote");
          } finally {
            if (id === ref.current) wait(false);
          }
        }}
      >
        <label>
          Base Sepolia · test USDC
          <input name="base" inputMode="decimal" defaultValue="0" />
        </label>
        <label>
          Job limit · test USDC
          <input name="cap" inputMode="decimal" defaultValue="0.01" />
        </label>
        <button className="outline" disabled={pending}>
          {pending ? "Requesting price…" : "Compare costs"}
        </button>
      </form>
      <button className="textLink" onClick={restore}>
        Last estimate in this tab
      </button>
      {last && <p role="status">Historical estimate · {last}</p>}
      <div role="status">
        {error && <p className="error">{error}</p>}
        {value && (
          <div className="quote">
            <b>
              {value.decision === "decline" ? "Declined" : "On hold"} ·{" "}
              {micro(value.total_micro)} test USDC
            </b>
            <p>{value.reason}</p>
            <p>
              Search {micro(value.price_micro)} · Shortfall{" "}
              {micro(value.shortfall_micro)} · Circle forwarding{" "}
              {micro(value.fee_micro)}. Network gas excluded. Direct relay
              requires its own gas budget.
            </p>
            <p>
              Unsigned · {date(value.checked_at)} · {value.timeout_seconds}s
              payment window
            </p>
          </div>
        )}
      </div>
    </details>
  );
}

function Index() {
  const [data, set] = useState<Comparison>();
  const [error, fail] = useState("");
  const [pending, wait] = useState(false);
  return (
    <section className="aside">
      <h3>Did reported TVL rise with supply?</h3>
      <p>Compare Fixed V2 supply and borrowing in USD from 3 to 5 Dec 2026.</p>
      {!data && (
        <button
          className="textLink"
          disabled={pending}
          onClick={async () => {
            wait(true);
            fail("");
            try {
              set(await get<Comparison>("index"));
            } catch (e) {
              fail(e instanceof Error ? e.message : "Unavailable");
            } finally {
              wait(false);
            }
          }}
        >
          {pending
            ? "Reading index…"
            : error
              ? "Retry comparison"
              : "Compare for free"}{" "}
          <ArrowRight size={16} />
        </button>
      )}
      <div role="status">
        {error && <p className="error">{error}</p>}
        {data && (
          <>
            <b>TVL {units(String(data.tvl_change))} USD</b>
            <p>
              Supply changed by {units(String(data.supply_change))} USD.
              Borrowing changed by {units(String(data.borrow_change))} USD. This
              index subtracts borrowing from supply. It cannot identify
              deposits.
            </p>
            <LinkOut href="https://defillama.com/yields/pool/ecf788e3-d2ef-4fdd-9ece-8a2d96226ddf">
              DefiLlama
            </LinkOut>
          </>
        )}
      </div>
    </section>
  );
}

function focusReport() {
  requestAnimationFrame(() => {
    const title = document.getElementById("result-question");
    title?.focus({ preventScroll: true });
    title?.closest("section")?.scrollIntoView({ block: "start" });
  });
}

function select(job: Job) {
  const c = cases.find((x) => x.title === job.title);
  const query = new URLSearchParams(
    c
      ? { case: c.id }
      : { pool: job.pool, start: String(job.start), end: String(job.end) },
  );
  if (window.location.search === "?" + query) focusReport();
  else window.history.pushState(null, "", "/research?" + query);
}

export default function Workspace() {
  const q = useSearchParams();
  const search = q.toString();
  const previous = useRef(search);
  useEffect(() => {
    if (search !== previous.current) focusReport();
    previous.current = search;
  }, [search]);
  const key = q.get("case") ?? "exits";
  const choice = cases.find((x) => x.id === key);
  const pool = q.get("pool"),
    start = Number(q.get("start")),
    end = Number(q.get("end"));
  const custom = q.has("pool") || q.has("start") || q.has("end");
  const valid =
    !q.has("case") &&
    (pool === "fixed" || pool === "yieldblox") &&
    Number.isInteger(start) &&
    Number.isInteger(end) &&
    start >= 1 &&
    end > start &&
    end - start <= 8 &&
    end <= 4294967295;
  const job = custom
    ? valid
      ? ({
          pool,
          start,
          end,
          title: "What changed the USDC held by this pool?",
        } as Job)
      : null
    : choice
      ? newJob(choice)
      : null;
  const [error, fail] = useState("");
  return (
    <div className="bench">
      <aside className="topics" id="questions" tabIndex={-1}>
        <h2 className="eyebrow">Investigations / Dec 2026</h2>
        {cases.map((c) => (
          <button
            key={c.id}
            className="case"
            aria-pressed={job?.start === c.start && job.title === c.title}
            onClick={() => {
              fail("");
              select(newJob(c));
            }}
          >
            {c.title}
            <small>{c.date}</small>
          </button>
        ))}
        <details className="aside">
          <summary>
            Choose a ledger range <ChevronDown size={16} />
          </summary>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const f = new FormData(e.currentTarget);
              const start = Number(f.get("start")),
                end = Number(f.get("end")),
                pool = f.get("pool") === "yieldblox" ? "yieldblox" : "fixed";
              if (end <= start || end - start > 8) {
                fail("Select 1–8 ledgers. The end is excluded.");
                return;
              }
              fail("");
              select({
                pool,
                start,
                end,
                title: "What changed the USDC held by this pool?",
              });
            }}
          >
            <label>
              Pool
              <select name="pool" defaultValue={valid ? pool : "fixed"}>
                <option value="fixed">Fixed V2</option>
                <option value="yieldblox">YieldBlox V2</option>
              </select>
            </label>
            <label>
              First ledger
              <input
                name="start"
                required
                type="number"
                min="1"
                max="4294967294"
                defaultValue={valid ? start : 65934718}
              />
            </label>
            <label>
              End · excluded
              <input
                name="end"
                required
                type="number"
                min="2"
                max="4294967295"
                defaultValue={valid ? end : 65934720}
              />
            </label>
            <button className="button">
              Read ledgers <ArrowRight size={16} />
            </button>
            {error && (
              <p className="error" role="alert">
                {error}
              </p>
            )}
          </form>
        </details>
      </aside>
      {job ? (
        <Analysis key={JSON.stringify(job)} job={job} />
      ) : (
        <section className="paper">
          <div role="alert" className="fault" id="result-question">
            Invalid investigation. Choose a listed question or a range of 1–8
            ledgers.
          </div>
        </section>
      )}
      <aside className="tools">
        <div className="aside">
          <ShieldCheck size={24} />
          <h3>Spending is off</h3>
          <p>
            Nightshift uses public data first. Opening this report never
            connects a wallet.
          </p>
        </div>
        <SearchPrice />
        <Index />
      </aside>
    </div>
  );
}
