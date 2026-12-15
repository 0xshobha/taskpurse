import { units } from "../amounts";
import type { components } from "../schema";

export type Instructions = components["schemas"]["Instructions"];
export type Review = components["schemas"]["Review"];
export type Entry = { input: Instructions; report?: Review; error?: string };
export const columns = "burn,recipient,credit_usdc,max_debit_usdc";
export const labels = {
  confirmed: "Credit finalized",
  exception: "Instructions differ",
  not_found: "Missing history",
  failed: "Stellar transaction failed",
  unsupported: "Not a supported burn",
  awaiting_circle: "Waiting for Circle",
  awaiting_mint: "Waiting for the mint",
  awaiting_finality: "Waiting for finality",
  conflict: "Records don’t reconcile",
  unavailable: "Source unavailable",
} satisfies Record<Review["status"], string>;

export const short = (value: string) =>
  value.length > 18 ? value.slice(0, 8) + "…" + value.slice(-6) : value;

// Only extract a public ID. The supplied URL is never fetched.
export function normalize(raw: string) {
  const text = raw.trim();
  const link =
    /^https:\/\/(?:stellar\.expert\/explorer\/testnet\/tx|horizon-testnet\.stellar\.org\/transactions)\/([a-f0-9]{64})\/?$/i.exec(
      text,
    );
  if (link) return link[1].toLowerCase();
  return /^[a-f0-9]{64}$/i.test(text) ? text.toLowerCase() : text;
}

function millionths(text: string) {
  const [whole, fraction = ""] = text.split(".");
  return BigInt(whole + fraction.padEnd(6, "0"));
}

function amount(raw: string, label: string) {
  const text = raw.trim();
  if (!text) return;
  if (/^[0-9]{1,32}(\.[0-9]{1,6})?$/.test(text)) {
    const scaled = millionths(text) * 10n;
    if (scaled > 0 && scaled < 2n ** 127n) return text;
  }
  throw new Error(
    label + " must be a positive USDC amount with up to six decimals.",
  );
}

export function instructions(
  burn: string,
  recipient = "",
  credit = "",
  limit = "",
): Instructions {
  const hash = normalize(burn);
  if (!/^[0-9a-f]{64}$/.test(hash)) {
    if (/^0x/i.test(hash) || /basescan/i.test(hash))
      throw new Error(
        "Use the original Stellar burn, not the Base transaction.",
      );
    throw new Error(
      "Use a 64-character Stellar Testnet hash or its Stellar Expert or Horizon transaction link.",
    );
  }
  const address = recipient.trim().toLowerCase();
  if (address && (!/^0x[0-9a-f]{40}$/.test(address) || /^0x0+$/.test(address)))
    throw new Error(
      "Enter a nonzero Base recipient with 0x followed by 40 hex digits.",
    );
  return {
    burn: hash,
    recipient: address || undefined,
    credit_usdc: amount(credit, "Expected credit"),
    max_debit_usdc: amount(limit, "Maximum debit"),
  };
}

export function parseRows(text: string) {
  const rows = text.split(/\r?\n/);
  const seen = new Set<string>();
  const inputs: Instructions[] = [];
  for (const [index, line] of rows.entries()) {
    if (!line.trim()) continue;
    const cells = line.split(/[,\t]/).map((cell) => cell.trim());
    if (index === 0 && cells.join(",") === columns) continue;
    if (inputs.length === 10)
      throw new Error("Check up to 10 transfers at a time.");
    try {
      if (cells.length > 4)
        throw new Error("Use only the four supported columns.");
      const input = instructions(cells[0], cells[1], cells[2], cells[3]);
      if (seen.has(input.burn))
        throw new Error("Duplicate burn. Keep one row per transfer.");
      seen.add(input.burn);
      inputs.push(input);
    } catch (error) {
      throw new Error("Row " + (index + 1) + " · " + (error as Error).message);
    }
  }
  if (!inputs.length)
    throw new Error("Paste at least one public Stellar Testnet burn.");
  return inputs;
}

export function canRetry(entry: Entry) {
  return !entry.report || entry.report.retryable;
}

export function state(entry: Entry) {
  return entry.report?.status ?? (entry.error ? "read_error" : "unchecked");
}

export function displayUsdc(decimal: string) {
  const [whole, fraction = ""] = units(decimal).split(".");
  return whole + "." + fraction.padEnd(2, "0");
}

export function confirmedTotals(rows: Entry[]) {
  let credit = 0n;
  let fee = 0n;
  for (const { report } of rows) {
    if (report?.status !== "confirmed" || !report.credit) continue;
    credit += millionths(report.credit.credit_usdc);
    fee += millionths(report.credit.fee_usdc);
  }
  const exact = (amount: bigint) =>
    String(amount / 1000000n) +
    "." +
    String(amount % 1000000n).padStart(6, "0");
  return {
    credit_usdc: exact(credit),
    fee_usdc: exact(fee),
    debit_usdc: exact(credit + fee),
  };
}

export function exportRows(rows: Entry[], kind: "csv" | "json") {
  const text =
    kind === "json"
      ? JSON.stringify(
          {
            route: "Stellar Testnet to Base Sepolia",
            confirmed_only: confirmedTotals(rows),
            scope:
              "Public credit checks only. Seller payment and delivery are separate.",
            rows: rows.map((row) => ({ status: state(row), ...row })),
          },
          null,
          2,
        )
      : [
          columns +
            ",credit_status,stage,differences,actual_recipient,debit_usdc,fee_usdc,actual_credit_usdc,ledger,base_mint_tx,block,checked_at,source_network,destination_network,instructions_supplied,job,seller_payment,delivery",
          ...rows.map(({ input, report, error }) => {
            const c = report?.credit;
            return [
              input.burn,
              input.recipient,
              input.credit_usdc,
              input.max_debit_usdc,
              state({ input, report, error }),
              report?.stage,
              report?.differences.join("|"),
              c?.recipient,
              c?.debit_usdc,
              c?.fee_usdc,
              c?.credit_usdc,
              report?.ledger,
              report?.mint,
              c?.block,
              report?.checked_at,
              "Stellar Testnet",
              "Base Sepolia",
              [input.recipient, input.credit_usdc, input.max_debit_usdc].some(
                Boolean,
              )
                ? "yes"
                : "no",
              report?.job,
              "unchecked",
              "unchecked",
            ].join(",");
          }),
        ].join("\r\n") + "\r\n";
  return (
    "data:" +
    (kind === "csv" ? "text/csv" : "application/json") +
    ";charset=utf-8," +
    encodeURIComponent(text)
  );
}

function validCredit(c: NonNullable<Review["credit"]>) {
  const amounts = [c.debit_usdc, c.fee_usdc, c.credit_usdc, c.fee_limit_usdc];
  if (
    !amounts.every(
      (a) => typeof a === "string" && /^[0-9]{1,32}\.[0-9]{6}$/.test(a),
    )
  )
    return false;
  const [gross, fee, net, limit] = amounts.map(millionths);
  return (
    net > 0n &&
    gross === net + fee &&
    fee <= limit &&
    limit < gross &&
    /^0x[0-9a-f]{40}$/.test(c.recipient)
  );
}

export async function read(
  input: Instructions,
  signal: AbortSignal,
): Promise<Entry> {
  try {
    const response = await fetch("/api/v1/transfers/check", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: AbortSignal.any([signal, AbortSignal.timeout(32000)]),
      cache: "no-store",
      credentials: "omit",
      body: JSON.stringify(input),
    });
    if (!response.ok) throw Error();
    const report: Review = await response.json();
    if (
      !Object.hasOwn(labels, report.status) ||
      !/^[a-f0-9]{64}$/.test(report.instructions.burn) ||
      !Number.isFinite(Date.parse(report.checked_at)) ||
      !Array.isArray(report.differences) ||
      (report.status === "exception") !== report.differences.length > 0 ||
      (report.credit &&
        (!validCredit(report.credit) || report.stage !== "complete")) ||
      (input.burn === "recorded"
        ? !report.recorded
        : report.instructions.burn !== input.burn) ||
      !!report.credit !==
        (report.status === "confirmed" || report.status === "exception")
    )
      throw Error();
    return { input: report.instructions, report };
  } catch {
    return {
      input,
      error:
        "Couldn’t reach the checker or confirm its response. Retry the same transfer.",
    };
  }
}
