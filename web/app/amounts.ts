export const units = (s: string) => {
  const [whole, part] = s.split(".");
  const digits = part?.replace(/0+$/, "");
  return (
    whole.replace("-", "−").replace(/\B(?=(\d{3})+(?!\d))/g, ",") +
    (digits ? "." + digits : "")
  );
};
export const micro = (n: number) =>
  units(Math.floor(n / 1e6) + "." + String(n % 1e6).padStart(6, "0"));
export const priceInput = (v: string) => {
  if (!/^\d{1,4}(\.\d{1,6})?$/.test(v))
    throw new Error("Enter 0–9999 USDC with up to six decimals.");
  const [a, b = ""] = v.split(".");
  return Number(a) * 1e6 + Number(b.padEnd(6, "0"));
};
