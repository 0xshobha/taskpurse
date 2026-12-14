import { origin } from "./site";
import type { Metadata } from "next";
import Link from "next/link";
import Image from "next/image";
import { HeaderAction } from "./header-action";
import "@fontsource-variable/archivo";
import "@fontsource/ibm-plex-mono/latin-500.css";
import "./style.css";
export const metadata: Metadata = {
  metadataBase: origin,
  title: {
    default: "TaskPurse — Spending limits for research agents",
    template: "%s · TaskPurse",
  },
  description:
    "Inspect USDC movements in Blend pools on Stellar. Nightshift compares ledger evidence with optional service costs before any spending decision.",
};
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <a className="skip" href="#main">
          Skip to content
        </a>
        <header>
          <nav className="wrap">
            <Link href="/" className="brand">
              <Image width={36} height={36} alt="" src="/icon.svg" />
              TaskPurse
            </Link>
            <div className="navlinks">
              <Link href="/run">Testnet run</Link>
              <Link href="/verify">Verify transfer</Link>
              <Link href="/developers">Developers</Link>
            </div>
            <span className="testnet">
              <i />
              Testnet preview
            </span>
            <HeaderAction />
          </nav>
        </header>
        <main id="main">{children}</main>
        <footer className="wrap">
          <strong>TaskPurse</strong>
          <Link href="/run">Testnet run</Link>
          <span>Public research · Testnet transfers</span>
          <Link href="/verify">Verify transfer</Link>
          <Link href="/developers">Developers ↗</Link>
        </footer>
      </body>
    </html>
  );
}
