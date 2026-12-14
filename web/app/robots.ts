import type { MetadataRoute } from "next";
import { origin } from "./site";
export default function robots(): MetadataRoute.Robots {
  return {
    rules: [
      {
        userAgent: ["*", "OAI-SearchBot"],
        allow: ["/", "/api/openapi.json"],
        disallow: ["/api/v1/", "/research?"],
      },
      { userAgent: ["GPTBot"], disallow: "/" },
    ],
    sitemap: new URL("/sitemap.xml", origin).href,
  };
}
