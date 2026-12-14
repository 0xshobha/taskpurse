import { canonical } from "../site";
import type { Metadata } from "next";
import { connection } from "next/server";
import Workspace from "./workspace";

export const metadata: Metadata = {
  alternates: canonical("/research"),
  title: "Nightshift · Blend pool research",
  description:
    "Trace withdrawals, loan repayments, and changes in USDC held by a Blend pool on Stellar. Check the source ledgers without signing.",
};
export default async function Research() {
  await connection();
  return (
    <div className="wrap work">
      <div className="bar">
        <div>
          <div className="eyebrow">
            <span className="disc" /> Nightshift / Research
          </div>
          <h1>Pool investigation</h1>
        </div>
        <div className="read">Public Stellar data · No wallet required</div>
      </div>
      <a className="textLink chooser" href="#questions">
        Change investigation ↓
      </a>
      <Workspace />
    </div>
  );
}
