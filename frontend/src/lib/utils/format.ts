const UNITS = ["B", "KB", "MB", "GB"] as const;

export function formatBytes(bytes: number): string {
  if (bytes <= 0) {
    return "0 B";
  }
  let value = bytes;
  let unitIndex = 0;
  while (value >= 1024 && unitIndex < UNITS.length - 1) {
    value /= 1024;
    unitIndex += 1;
  }
  const isWhole = Number.isInteger(value);
  const rounded = value >= 10 || unitIndex === 0 || isWhole ? Math.round(value) : value.toFixed(1);
  return `${String(rounded)} ${UNITS[unitIndex] ?? "B"}`;
}

export function formatScore(score: number | null): string {
  if (score === null) {
    return "—";
  }
  return `${String(Math.round(score * 100))}%`;
}
