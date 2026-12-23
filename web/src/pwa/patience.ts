// Pure, so vitest can test it; sw.ts is bundled with it.

/**
 * The result of `work`, or that of `fallback` when `work` takes longer than `ms`. Without a
 * fallback (undefined) it keeps waiting for `work`. A `work` that fails in time fails here too.
 */
export async function withPatience<T>(work: Promise<T>, ms: number, fallback: () => Promise<T | undefined>): Promise<T> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const late = new Promise<"late">((resolve) => {
    timer = setTimeout(() => resolve("late"), ms);
  });
  try {
    const first = await Promise.race([work.then((value) => ({ value })), late]);
    if (first !== "late") return first.value;
  } finally {
    clearTimeout(timer);
  }
  const other = await fallback();
  if (other === undefined) return work;
  work.catch(() => undefined); // nobody waits for it any more
  return other;
}
