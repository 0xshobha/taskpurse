"use client";

import { useSyncExternalStore } from "react";
import { CopyValue } from "./copy-value";
import styles from "./research/reproduce.module.css";

const subscribe = () => () => undefined;

export function ExampleCommand({ transfer = false }: { transfer?: boolean }) {
  const origin = useSyncExternalStore(
    subscribe,
    () => window.location.origin,
    () => "",
  );
  const path = transfer ? "transfers/check" : "follow";
  const body = transfer
    ? { burn: "recorded" }
    : { pool: "yieldblox", start: 65943628, end: 65943636, follow: 16 };
  if (!origin) return null;
  return (
    <CopyValue
      className={styles.snippet}
      name={transfer ? "transfer command" : "YieldBlox command"}
      value={`curl --fail-with-body --silent --show-error --json '${JSON.stringify(body)}' '${origin}/api/v1/${path}'`}
    />
  );
}
