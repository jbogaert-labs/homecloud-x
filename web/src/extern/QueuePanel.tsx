// The queue under the files of External storage: what is running, waiting, failed and done.

import { type JSX, useCallback, useEffect, useRef, useState } from "react";
import { errorText, fmt, t } from "../i18n";
import { Button, IconButton } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { Icon } from "../ui/Icon";
import { toast } from "../ui/toast";
import { act, getQueue, isSending, onChange, type Queue, type Transfer, type TransferState } from "./transfers";

const WHY = [
  "unreachable",
  "closed",
  "server",
  "incomplete",
  "auth",
  "host_key",
  "private",
  "admin_only",
  "no_connection",
  "readonly",
  "denied",
  "not_found",
  "no_room",
  "is_dir",
  "not_dir",
  "invalid",
  "source_gone",
  "target_gone",
  "too_many_items",
  "too_deep",
  "files_no_room",
  "files_denied",
] as const;

function why(code: string): string {
  const known = WHY.find((w) => w === code);
  return known ? t(`extern.why.${known}`) : t("extern.why.unknown");
}

const count = (q: Queue, ...states: TransferState[]): number =>
  states.reduce((n, s) => n + (q.counts[s]?.count ?? 0), 0);

export function QueuePanel({ onDone }: { onDone(): void }): JSX.Element | null {
  const [queue, setQueue] = useState<Queue | null>(null);
  const finished = useRef<number | null>(null);
  const done = useRef(onDone);
  done.current = onDone;

  const load = useCallback(async (): Promise<boolean> => {
    const q = await getQueue();
    setQueue(q);
    const n = count(q, "done");
    // Something arrived since the last look: the list above may be out of date
    if (finished.current !== null && n > finished.current && count(q, "running", "waiting", "receiving") === 0)
      done.current();
    if (count(q, "running", "waiting", "receiving") === 0) finished.current = n;
    else finished.current ??= n;
    return count(q, "running", "receiving", "waiting") > 0;
  }, []);

  useEffect(() => {
    let timer = 0;
    let stopped = false;
    const round = async (): Promise<void> => {
      window.clearTimeout(timer);
      const active = await load().catch(() => true);
      window.clearTimeout(timer);
      if (!stopped) timer = window.setTimeout(() => void round(), document.hidden ? 15_000 : active ? 1_500 : 15_000);
    };
    void round();
    const off = onChange(() => void round());
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      off();
    };
  }, [load]);

  async function run(action: "pause" | "resume" | "remove" | "clear", ids?: string[]): Promise<void> {
    try {
      await act(action, ids);
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  async function removeAll(): Promise<void> {
    const ok = await confirm({
      title: t("extern.queue.removeAllTitle"),
      message: t("extern.queue.removeAllText"),
      confirm: t("extern.queue.removeAll"),
      danger: true,
    });
    if (ok) await run("remove");
  }

  if (!queue || queue.items.length === 0) return null;
  const total = count(queue, "receiving", "waiting", "running", "paused", "failed", "done", "skipped");
  const ready = count(queue, "done", "skipped");
  return (
    <section className="extern-queue" aria-labelledby="extern-queue">
      <header>
        <h2 id="extern-queue">{t("extern.queue.title")}</h2>
        <span className="muted" role="status">
          {t("extern.queue.summary", { done: fmt.number(ready), total: fmt.number(total) })}
        </span>
        <span className="extern-queue-buttons">
          {count(queue, "waiting", "running") > 0 && (
            <Button variant="ghost" icon="pause" onClick={() => void run("pause")}>
              {t("extern.queue.pauseAll")}
            </Button>
          )}
          {count(queue, "paused", "failed") > 0 && (
            <Button variant="ghost" icon="play" onClick={() => void run("resume")}>
              {t("extern.queue.resumeAll")}
            </Button>
          )}
          {ready > 0 && (
            <Button variant="ghost" onClick={() => void run("clear")}>
              {t("extern.queue.clear")}
            </Button>
          )}
          {ready < total && (
            <Button variant="ghost" icon="trash" onClick={() => void removeAll()}>
              {t("extern.queue.removeAll")}
            </Button>
          )}
        </span>
      </header>
      <ul>
        {queue.items.map((x) => (
          <Row key={x.id} x={x} run={run} />
        ))}
      </ul>
      {queue.truncated && <p className="muted">{t("extern.queue.more", { n: fmt.number(queue.items.length) })}</p>}
    </section>
  );
}

function Row({
  x,
  run,
}: {
  x: Transfer;
  run(a: "pause" | "resume" | "remove", ids: string[]): Promise<void>;
}): JSX.Element {
  const lost = x.state === "receiving" && !isSending(x.id);
  const moving = x.state === "running" || x.state === "receiving" || (x.done > 0 && x.done < x.size);
  const side = x.direction === "up" ? t("extern.queue.up") : t("extern.queue.down");
  return (
    <li className={`extern-transfer ${x.state}`} data-state={x.state}>
      <span title={side} role="img" aria-label={side}>
        <Icon name={x.direction === "up" ? "upload" : "download"} size={16} />
      </span>
      <span className="extern-transfer-main">
        <span className="extern-transfer-name">{x.path}</span>
        {moving && x.size > 0 && <progress max={x.size} value={Math.min(x.done, x.size)} aria-label={x.path} />}
        <span className="muted">
          {t(`extern.state.${x.state}`)}
          {x.is_dir || x.size === 0 ? "" : moving ? ` · ${fmt.bytes(x.done)} / ${fmt.bytes(x.size)}` : ` · ${fmt.bytes(x.size)}`}
          {x.error ? ` · ${why(x.error)}` : ""}
          {x.state === "waiting" && x.next_at ? ` · ${t("extern.queue.again", { time: fmt.time(x.next_at) })}` : ""}
        </span>
        {lost && <span className="extern-warning">{t("extern.queue.pickAgain")}</span>}
      </span>
      <span className="extern-transfer-actions">
        {(x.state === "waiting" || x.state === "running") && (
          <IconButton icon="pause" label={t("extern.queue.pause")} onClick={() => void run("pause", [x.id])} />
        )}
        {(x.state === "paused" || x.state === "failed") && (
          <IconButton
            icon={x.state === "failed" ? "rotate" : "play"}
            label={x.state === "failed" ? t("extern.queue.retry") : t("extern.queue.resume")}
            onClick={() => void run("resume", [x.id])}
          />
        )}
        <IconButton icon="trash" label={t("extern.queue.remove")} onClick={() => void run("remove", [x.id])} />
      </span>
    </li>
  );
}
