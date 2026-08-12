export function nfmt(n?: number | null): string {
  return Number(n || 0).toLocaleString("vi-VN");
}

export function fmtDate(s?: string | null): string {
  if (!s) return "—";
  try {
    return new Date(s).toLocaleDateString("vi-VN");
  } catch {
    return s;
  }
}
