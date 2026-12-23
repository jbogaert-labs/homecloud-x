// The sites of FileZilla as connections: choose the exported file, see what came over.

import { type ChangeEvent, type JSX, useRef, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { toast } from "../ui/toast";

interface Outcome {
  added: { name: string; password: boolean }[];
  skipped: { name: string; reason: string }[];
}

const REASONS = ["protocol", "invalid", "exists", "private", "too_many"] as const;

export function FilezillaButton({ onDone }: { onDone(): void }): JSX.Element {
  const input = useRef<HTMLInputElement | null>(null);
  const [busy, setBusy] = useState(false);
  const [outcome, setOutcome] = useState<Outcome | null>(null);

  async function pick(ev: ChangeEvent<HTMLInputElement>): Promise<void> {
    const file = ev.target.files?.[0];
    ev.target.value = "";
    if (!file) return;
    setBusy(true);
    try {
      const res = await api.rawRequest("/api/v1/extern/import/filezilla", {
        method: "POST",
        headers: { "Content-Type": "application/xml" },
        body: file,
      });
      setOutcome((await res.json()) as Outcome);
      onDone();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  const bare = outcome?.added.filter((a) => !a.password).map((a) => a.name) ?? [];
  return (
    <>
      <Button icon="upload" busy={busy} title={t("extern.filezilla.help")} onClick={() => input.current?.click()}>
        {t("extern.filezilla.action")}
      </Button>
      <input ref={input} type="file" accept=".xml,text/xml,application/xml" hidden onChange={(e) => void pick(e)} />
      {outcome && (
        <Dialog title={t("extern.filezilla.action")} onClose={() => setOutcome(null)} size="m">
          <p role="status">{t("extern.filezilla.added", { count: outcome.added.length, n: outcome.added.length })}</p>
          {bare.length > 0 && <p>{t("extern.filezilla.noPassword", { names: bare.join(", ") })}</p>}
          {outcome.skipped.length > 0 && (
            <>
              <p>{t("extern.filezilla.skipped")}:</p>
              <ul>
                {outcome.skipped.map((s, i) => {
                  const reason = REASONS.find((r) => r === s.reason) ?? "invalid";
                  return <li key={`${i}-${s.name}`}>{`${s.name}: ${t(`extern.filezilla.${reason}`)}`}</li>;
                })}
              </ul>
            </>
          )}
          <p className="row">
            <Button variant="primary" onClick={() => setOutcome(null)}>
              {t("extern.filezilla.close")}
            </Button>
          </p>
        </Dialog>
      )}
    </>
  );
}
