import type { NextConfig } from "next";
const api = process.env.TASKPURSE_API ?? "http://127.0.0.1:8132";
const config: NextConfig = {
  output: process.env.TASKPURSE_CONTAINER ? "standalone" : undefined,
  poweredByHeader: false,
  // Let FastAPI finish its 95-second ledger check or return a useful error.
  experimental: { proxyTimeout: 105_000 },
  async rewrites() {
    return [{ source: "/api/:path*", destination: api + "/:path*" }];
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "no-referrer" },
          { key: "X-Frame-Options", value: "DENY" },
        ],
      },
    ];
  },
};
export default config;
