// Number formatting. Anything not measured yet is an em dash (CLAUDE.md rule 2).

export const DASH = "—";

export function isNum(v: unknown): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

export function pct(v: number | null | undefined, digits = 0): string {
  return isNum(v) ? `${(v * 100).toFixed(digits)}%` : DASH;
}

export function signedPct(v: number | null | undefined, digits = 1): string {
  if (!isNum(v)) return DASH;
  const s = (v * 100).toFixed(digits);
  return `${v > 0 ? "+" : ""}${s}%`;
}

export function ms(v: number | null | undefined, digits = 0): string {
  return isNum(v) ? `${v.toFixed(digits)} ms` : DASH;
}

export function secs(v: number | null | undefined, digits = 2): string {
  return isNum(v) ? `${v.toFixed(digits)} s` : DASH;
}

export function int(v: number | null | undefined): string {
  return isNum(v) ? Math.round(v).toLocaleString("en-US") : DASH;
}

export function bytes(v: number | null | undefined): string {
  if (!isNum(v)) return DASH;
  if (v >= 1e6) return `${(v / 1e6).toFixed(2)} MB`;
  if (v >= 1e3) return `${(v / 1e3).toFixed(1)} kB`;
  return `${v} B`;
}

export function resultValue(
  format: string,
  value: number | string | boolean | null,
  plusMinus: number | null,
  of: number | null,
): string {
  if (value === null || value === undefined) return DASH;
  const pm = (x: string) => (isNum(plusMinus) ? `${x} ± ${format === "ms" ? plusMinus.toFixed(1) : plusMinus.toFixed(3)}` : x);
  switch (format) {
    case "fixed3":
      return isNum(value) ? pm(value.toFixed(3)) : DASH;
    case "pct":
      return isNum(value) ? pm(pct(value, 1)) : DASH;
    case "ms":
      return isNum(value) ? pm(ms(value, 1)) : DASH;
    case "int":
      return isNum(value) ? int(value) : DASH;
    case "count":
      return isNum(value) ? (isNum(of) ? `${int(value)} of ${int(of)}` : int(value)) : DASH;
    case "yesno":
      return value === true ? "yes" : value === false ? "no" : DASH;
    default:
      return String(value);
  }
}
