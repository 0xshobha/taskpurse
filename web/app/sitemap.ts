import type { MetadataRoute } from "next";
import { origin, publicPages } from "./site";
export default function sitemap(): MetadataRoute.Sitemap {
  return publicPages.map((page) => ({ url: new URL(page, origin).href }));
}
