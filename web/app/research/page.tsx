import type { Metadata } from "next";
import Workspace from "./workspace";

export const metadata: Metadata = {
  title: "Nightshift · Blend pool research",
  description:
    "Trace withdrawals, loan repayments, and changes in USDC held by a Blend pool on Stellar. Check the source ledgers without signing.",
};
export default async function Research({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const q = await searchParams;
  const initial = typeof q.case === "string" ? q.case : "exits";
  return (
    <div className="wrap work">
      <div className="bar">
        <div>
          <div className="eyebrow">
            <span className="disc" /> Nightshift / Research
          </div>
          <h1>Pool investigation</h1>
        </div>
        <div className="read">Stellar public network · Read only</div>
      </div>
      <Workspace key={initial} initial={initial} />
    </div>
  );
}
