"use client";
import { useState } from "react";
import { Copy } from "lucide-react";

export function CopyValue({
  name,
  value,
  className,
}: {
  name: string;
  value: string;
  className: string;
}) {
  const [status, set] = useState("");
  return (
    <div className={className}>
      <button
        type="button"
        aria-label={"Copy " + name}
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(value);
            set("Copied");
          } catch {
            set("Select the text below to copy");
          }
        }}
      >
        {name}
        <Copy size={14} />
      </button>
      <span role="status">{status}</span>
      <code>{value}</code>
    </div>
  );
}
