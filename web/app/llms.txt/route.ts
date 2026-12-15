import { origin } from "../site";
export const dynamic = "force-static";
export function GET() {
  return new Response(
    [
      "# TaskPurse",
      "",
      "> Inspect public Stellar pool movements, verify testnet transfers, and compare hypothetical research costs.",
      "",
      "## Documentation",
      "- [API and units](" + origin + "developers)",
      "- [Read-only MCP tools](" + origin + "developers#agent)",
      "- [OpenAPI](" + origin + "api/openapi.json)",
      "- [Recorded testnet run](" + origin + "run)",
      "- [Nightshift research](" + origin + "research)",
      "- [Reconcile an agent transfer](" + origin + "developers#transfers)",
      "- [Testnet transfer checks](" + origin + "verify)",
      "",
      "Research uses public Stellar records. Every budget comparison is an estimate. Private previews require the same browser session. No web route signs or sends funds.",
    ].join("\n"),
    { headers: { "Content-Type": "text/plain; charset=utf-8" } },
  );
}
