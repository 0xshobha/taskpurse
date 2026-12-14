export const origin = new URL(
  process.env.TASKPURSE_ORIGIN || "http://127.0.0.1:3032",
);
export const publicPages = ["/", "/research", "/developers", "/verify", "/run"];
export function canonical(path: string) {
  return { canonical: new URL(path, origin).href };
}
