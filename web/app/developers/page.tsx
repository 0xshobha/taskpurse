import Link from "next/link";
export const metadata = { title: "Developers" };
export default function Developers() {
  return (
    <article className="wrap work">
      <div className="eyebrow">TaskPurse / HTTP API</div>
      <h1>Read a pool balance change</h1>
      <p>
        Request one to eight Stellar ledgers without a wallet or API key. The
        start is inclusive and the end is exclusive.
      </p>
      <Link
        className="out"
        href="/api/v1/research?pool=fixed&start=65934719&end=65934720"
        prefetch={false}
      >
        Open example JSON ↗
      </Link>
      <p>
        Amounts use seven decimal places. A 409 means incomplete coverage. A 503
        means a source is unavailable. Retry the same range. No read can
        authorize spending.
      </p>
      <a className="out" href="/api/openapi.json">
        OpenAPI schema ↗
      </a>
    </article>
  );
}
