import { useEffect, useRef, useState } from "react";
import { canRetry, read, type Entry, type Instructions } from "./review";

function delay(signal: AbortSignal) {
  return new Promise<void>((resolve) => {
    const timer = window.setTimeout(resolve, 30000);
    signal.addEventListener(
      "abort",
      () => {
        window.clearTimeout(timer);
        resolve();
      },
      { once: true },
    );
  });
}

export function useReviews() {
  const controller = useRef<AbortController | null>(null);
  const [rows, setRows] = useState<Entry[]>([]);
  const [active, setActive] = useState<number>();
  const [remaining, setRemaining] = useState(0);
  const [selected, select] = useState(0);
  const [stopped, setStopped] = useState(false);
  const [ended, setEnded] = useState(false);
  const busy = active !== undefined || remaining > 0;
  useEffect(() => () => controller.current?.abort(), []);

  function stop() {
    controller.current?.abort();
    setActive(undefined);
    setRemaining(0);
    setStopped(true);
  }

  function reset() {
    stop();
    setRows([]);
    setStopped(false);
    setEnded(false);
    select(0);
  }

  async function run(source: Entry[], watch = false) {
    controller.current?.abort();
    controller.current = new AbortController();
    const signal = controller.current.signal;
    setStopped(false);
    setEnded(false);
    setRows(source);
    // A batch reads one hash at a time. A watch only follows one unresolved hash.
    const work = source.slice();
    for (let round = 0; round < (watch ? 3 : 1); round++) {
      if (watch) {
        setRemaining(3 - round);
        await delay(signal);
        if (signal.aborted) return;
      }
      for (const [index, item] of work.entries()) {
        if (!canRetry(item)) continue;
        setActive(index);
        const value = await read(item.input, signal);
        if (signal.aborted) return;
        work[index] = value;
        setRows(work.slice());
        setActive(undefined);
      }
      if (!work.some(canRetry)) break;
    }
    setRemaining(0);
    if (watch && work.some(canRetry)) setEnded(true);
  }

  function start(inputs: Instructions[]) {
    select(0);
    return run(inputs.map((input) => ({ input })));
  }

  return {
    rows,
    selected,
    select,
    busy,
    active,
    remaining,
    stopped,
    ended,
    start,
    reset,
    stop,
    retry: () => run(rows),
    watch: () => run(rows, true),
  };
}
