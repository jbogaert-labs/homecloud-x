// Unix permissions as three digits ("644"): who 0-2 (owner, group, others), what 0-2 (read,
// write, execute).

export function bit(mode: string, who: number, what: number): boolean {
  return (Number(mode[who]) & (4 >> what)) !== 0;
}

export function toggled(mode: string, who: number, what: number): string {
  const digits = [...mode];
  digits[who] = String(Number(digits[who]) ^ (4 >> what));
  return digits.join("");
}
