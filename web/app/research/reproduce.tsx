import { ChevronDown } from "lucide-react";
import { CopyValue } from "../copy-value";
import type { components } from "../schema";
import styles from "./reproduce.module.css";

type Schema = components["schemas"];

export function Reproduce({
  baseline,
  follow,
}: {
  baseline: Schema["Result"];
  follow?: Schema["FollowUp"];
}) {
  // This disclosure only renders after a successful client-side API response.
  const { pool, start, end } = baseline;
  const length = follow?.question.follow;
  const count = end - start;
  if (
    !["fixed", "yieldblox"].includes(pool) ||
    !Number.isInteger(start) ||
    !Number.isInteger(end) ||
    start < 1 ||
    count < 1 ||
    count > 8 ||
    end > 4294967295 ||
    (follow &&
      (follow.question.pool !== pool ||
        follow.question.start !== start ||
        follow.question.end !== end ||
        !length ||
        !Number.isInteger(length) ||
        length < 1 ||
        length > 16 ||
        end + length > 4294967295))
  )
    return null;
  const api = window.location.origin + "/api/v1";
  const command = length
    ? `curl --fail-with-body --silent --show-error --json '${JSON.stringify({ pool, start, end, follow: length })}' '${api}/follow'`
    : `curl --fail-with-body --silent --show-error '${api}/research?pool=${pool}&start=${start}&end=${end}'`;
  const invocation = JSON.stringify(
    {
      name: length ? "taskpurse_follow_position" : "taskpurse_check_pool",
      arguments: { pool, start, count, follow: length },
    },
    null,
    2,
  );
  return (
    <details className={styles.panel}>
      <summary>
        Run this investigation from code <ChevronDown size={16} />
      </summary>
      <p className="note">
        Read {count} {count === 1 ? "ledger" : "ledgers"} starting at {start}
        {length ? `, then follow the position for ${length} more` : ""}. Both
        calls are free. The API excludes ledger {end} from the starting
        interval.
      </p>
      <div key={invocation}>
        <CopyValue
          className={styles.snippet}
          name="cURL command"
          value={command}
        />
        <CopyValue
          className={styles.snippet}
          name="MCP request"
          value={invocation}
        />
      </div>
      <a className="out" href="/developers#agent">
        Connect an MCP client →
      </a>
    </details>
  );
}
