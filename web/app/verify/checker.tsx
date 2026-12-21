"use client";

import { ExampleCommand } from "../example-command";
import { useRef, useState } from "react";
import {
  ArrowRight,
  ChevronDown,
  Download,
  FileDown,
  ListChecks,
  Pause,
  RefreshCw,
  ScanLine,
  Timer,
  X,
} from "lucide-react";
import {
  canRetry,
  columns,
  confirmedTotals,
  displayUsdc,
  exportRows,
  instructions,
  labels,
  normalize,
  parseRows,
  short,
  type Entry,
} from "./review";
import { Compare, Inspector } from "./result";
import { useReviews } from "./use-reviews";
import s from "./verify.module.css";

const empty = { burn: "", recipient: "", credit: "", limit: "" };

function Downloads({ rows }: { rows: Entry[] }) {
  const batch = rows.length > 1;
  const name =
    "taskpurse-" + (batch ? "batch" : rows[0].input.burn.slice(0, 12));
  return (
    <div className={s.downloads}>
      <FileDown size={18} />{" "}
      <span>{batch ? "Export all rows" : "Save check"}</span>
      {(["json", "csv"] as const).map((kind) => (
        <a
          key={kind}
          href={exportRows(rows, kind)}
          download={name + "." + kind}
        >
          {kind.toUpperCase()} <Download size={15} />
        </a>
      ))}
    </div>
  );
}

function Queue({
  rows,
  selected,
  select,
  active,
}: {
  rows: Entry[];
  selected: number;
  select: (i: number) => void;
  active?: number;
}) {
  const confirmed = rows.filter((r) => r.report?.status === "confirmed").length;
  const open = rows.filter(canRetry).length;
  const totals = confirmedTotals(rows);
  return (
    <div className={s.queue}>
      <h3>
        {confirmed} confirmed · {rows.length - confirmed - open} to review ·{" "}
        {open} open
      </h3>
      {confirmed > 0 && (
        <p className="note">
          Confirmed rows only · {displayUsdc(totals.credit_usdc)} credited +{" "}
          {displayUsdc(totals.fee_usdc)} fees = {displayUsdc(totals.debit_usdc)}{" "}
          test USDC debited
        </p>
      )}
      {rows.map((row, i) => (
        <button
          type="button"
          aria-pressed={selected === i}
          key={row.input.burn}
          onClick={() => select(i)}
        >
          <code>{short(row.input.burn)}</code>
          <span>
            {active === i
              ? "Checking…"
              : row.report
                ? labels[row.report.status]
                : row.error
                  ? "Interrupted"
                  : "Unchecked"}
          </span>
        </button>
      ))}
    </div>
  );
}

export default function Checker() {
  const [batch, setBatch] = useState(false);
  const [values, setValues] = useState(empty);
  const [list, setList] = useState("");
  const [invalid, setInvalid] = useState("");
  const hash = useRef<HTMLInputElement>(null);
  const checks = useReviews();
  const { rows, active, selected, remaining, busy, stopped, ended } = checks;
  const current = rows[selected];
  const expected = [values.recipient, values.credit, values.limit].filter(
    Boolean,
  ).length;
  const unresolved = rows.filter(canRetry).length;
  const completed = rows.filter((r) => r.report || r.error).length;
  const label =
    busy && active !== undefined
      ? "Checking transfer " + (active + 1) + " of " + rows.length
      : remaining
        ? "Watching this burn. Up to " +
          remaining +
          " more reads, 30 seconds apart."
        : stopped
          ? "Stopped. Completed checks are still available."
          : ended
            ? "Watch finished. Check again later."
            : rows.length > 1
              ? completed +
                " of " +
                rows.length +
                " checked. Select a row for evidence."
              : current?.report
                ? (current.report.credit
                    ? displayUsdc(current.report.credit.credit_usdc) +
                      " test USDC · "
                    : "") + labels[current.report.status]
                : current?.error;
  function reset() {
    checks.reset();
    setInvalid("");
  }
  function clear() {
    reset();
    if (!batch) setValues(empty);
    if (batch) setList("");
    hash.current?.focus();
  }
  function submit() {
    if (unresolved) return void checks.retry();
    setInvalid("");
    try {
      const requests = batch
        ? parseRows(list)
        : [
            instructions(
              fields.burn,
              fields.recipient,
              fields.credit,
              fields.limit,
            ),
          ];
      void checks.start(requests);
    } catch (err) {
      setInvalid((err as Error).message);
    }
  }
  async function example() {
    reset();
    setBatch(false);
    setValues(empty);
    await checks.start([{ burn: "recorded" }]);
  }
  // Resolve the example into editable public inputs after the first response.
  const fromExample = !batch && !values.burn && !!current;
  const applied = fromExample ? current?.report?.instructions : undefined;
  const fields = applied
    ? {
        burn: applied.burn,
        recipient: applied.recipient ?? "",
        credit: applied.credit_usdc ?? "",
        limit: applied.max_debit_usdc ?? "",
      }
    : values;
  function edit(name: keyof typeof empty, value: string) {
    reset();
    setValues({
      ...(applied && name === "burn" ? empty : fields),
      [name]: name === "burn" ? normalize(value) : value,
    });
  }
  return (
    <div className={s.desk}>
      <div className={s.left}>
        <div className={s.mode} role="group" aria-label="Transfer review mode">
          <button
            aria-pressed={!batch}
            onClick={() => {
              if (batch) {
                reset();
                setBatch(false);
              }
            }}
          >
            <ScanLine size={17} /> Single transfer
          </button>
          <button
            aria-pressed={batch}
            onClick={() => {
              if (!batch) {
                reset();
                setBatch(true);
              }
            }}
          >
            <ListChecks size={18} /> Batch review
          </button>
        </div>
        <form
          noValidate
          onSubmit={(event) => {
            event.preventDefault();
            if (!busy) submit();
          }}
        >
          {batch ? (
            <>
              <label>
                Stellar burns
                <textarea
                  value={list}
                  rows={4}
                  autoComplete="off"
                  spellCheck={false}
                  aria-describedby="batch-guide"
                  onChange={(e) => {
                    reset();
                    setList(e.target.value);
                  }}
                  placeholder="Paste one hash or explorer link per line"
                />
              </label>
              <p id="batch-guide" className={s.help}>
                Up to 10 transfers, checked one at a time. Paste a column of
                hashes or include optional instructions from a spreadsheet.
              </p>
              <details key="batch">
                <summary>
                  Spreadsheet format <ChevronDown size={17} />
                </summary>
                <code>{columns}</code>
                <p className="note">
                  Use commas or tabs. Keep missing fields empty. The first
                  column also accepts Stellar Expert or Horizon links.
                </p>
                <a
                  className="out"
                  download="taskpurse-template.csv"
                  href={
                    "data:text/csv;charset=utf-8," +
                    encodeURIComponent(columns + "\r\n")
                  }
                >
                  Download CSV template <Download size={15} />
                </a>
              </details>
            </>
          ) : (
            <>
              <label>
                Stellar Testnet transaction hash
                <input
                  ref={hash}
                  spellCheck={false}
                  autoComplete="off"
                  autoCapitalize="none"
                  placeholder="Paste a burn hash or explorer link"
                  required
                  pattern="[0-9A-Fa-f]{64}"
                  value={fields.burn}
                  aria-describedby="hash-guide"
                  onChange={(e) => edit("burn", e.target.value)}
                />
              </label>
              <p id="hash-guide" className={s.help}>
                Use a recent USDC burn, or paste its Stellar Expert or Horizon
                link.
              </p>
              <details key="single" className={s.expectations}>
                <summary>
                  Compare instructions{" "}
                  <span>
                    {applied
                      ? "3 set"
                      : expected
                        ? expected + " set"
                        : "Optional"}{" "}
                    <ChevronDown size={17} />
                  </span>
                </summary>
                <label>
                  Expected Base recipient
                  <input
                    value={fields.recipient}
                    autoComplete="off"
                    spellCheck={false}
                    placeholder="0x…"
                    onChange={(e) => edit("recipient", e.target.value)}
                  />
                </label>
                <div className={s.amounts}>
                  <label>
                    Expected credit
                    <input
                      inputMode="decimal"
                      value={fields.credit}
                      placeholder="USDC"
                      onChange={(e) => edit("credit", e.target.value)}
                    />
                  </label>
                  <label>
                    Maximum debit
                    <input
                      inputMode="decimal"
                      value={fields.limit}
                      placeholder="USDC"
                      onChange={(e) => edit("limit", e.target.value)}
                    />
                  </label>
                </div>
                <p className="note">
                  Credit is the exact amount after fees. The debit limit
                  includes the Circle fee. Use up to six decimals.
                </p>
              </details>
            </>
          )}
          {invalid && (
            <p role="alert" className="error">
              {invalid}
            </p>
          )}
          <div className={s.actions}>
            {busy ? (
              <button
                type="button"
                className="outline"
                key="stop"
                onClick={checks.stop}
              >
                <Pause size={15} />{" "}
                {remaining ? "Stop watching" : "Stop checking"}
              </button>
            ) : unresolved ? (
              <button
                type="button"
                className="button"
                key="retry"
                onClick={checks.retry}
              >
                <RefreshCw size={16} />
                {rows.length > 1 ? "Retry open rows" : "Retry check"}
              </button>
            ) : (
              <button type="submit" className="button" key="submit">
                {current
                  ? "Check again"
                  : batch
                    ? "Review transfers"
                    : "Verify transfer"}{" "}
                <ArrowRight size={17} />
              </button>
            )}
            {!batch && !current && !values.burn && !expected && (
              <button
                id="nightshift"
                className="textLink"
                type="button"
                onClick={example}
              >
                Check Nightshift example <ArrowRight size={16} />
              </button>
            )}
            {(batch ? list : !!current || values.burn || expected > 0) && (
              <button type="button" onClick={clear}>
                <X size={16} /> Clear
              </button>
            )}
          </div>
          <div role="status" className={s.status}>
            {label}
          </div>
        </form>
        {!batch && !current && !values.burn && !expected && (
          <div className={s.caption}>
            No hash handy? Try our recorded 0.60 test USDC transfer with a 0.66
            spending limit.
            <details>
              <summary>Expected recipient and cURL request</summary>
              <code style={{ overflowWrap: "anywhere" }}>
                0x32e75afd623a2203876aca849099898e7869b2ab
              </code>
              <ExampleCommand transfer />
            </details>
          </div>
        )}
        {rows.length > 1 && (
          <Queue
            rows={rows}
            active={active}
            selected={selected}
            select={checks.select}
          />
        )}
        {!busy && !batch && current?.report?.retryable && (
          <button className="out" onClick={checks.watch}>
            <Timer size={17} /> Watch for up to 3 reads · 30s apart
          </button>
        )}
        {!busy && current && completed > 0 && <Downloads rows={rows} />}
        {current && !busy && current.report && (
          <a href="#transfer-evidence" className={s.jump}>
            See the evidence ↓
          </a>
        )}
      </div>
      <div className={s.right} id="transfer-evidence">
        <Inspector
          entry={current}
          checking={active === selected}
          stopped={stopped}
        />
      </div>
      {current?.report && <Compare data={current.report} />}
    </div>
  );
}
