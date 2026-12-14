import { units } from "../amounts";
import type { components } from "../schema";
type Models = components["schemas"];
export const pools = {
  fixed: "Blend Fixed V2",
  yieldblox: "Blend YieldBlox V2",
};
export const date = (s: string) =>
  new Date(s).toISOString().replace("T", " ").slice(0, 19) + " UTC";
export function brief(data: Models["FollowUp"]) {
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
