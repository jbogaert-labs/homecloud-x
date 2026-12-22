// Websites overnemen uit changedetection.io of uit een lijst adressen (POST /websites/import).

import { type JSX, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { toast } from "../ui/toast";
import { API } from "./WebsitesPage";

export function ImportDialog({ onClose }: { onClose: (done: boolean) => void }): JSX.Element {
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function send() {
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.rawRequest(`${API}/import`, { method: "POST", body: file });
      const r = (await res.json()) as { added: number; skipped: number; unfiltered: number };
      toast(t("websites.importDone", { n: r.added, skipped: r.skipped }));
      if (r.unfiltered > 0) toast(t("websites.importPaused", { n: r.unfiltered }));
      onClose(true);
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  }

  return (
    <Dialog
      title={t("websites.importTitle")}
      onClose={() => onClose(false)}
      actions={
        <>
          <Button onClick={() => onClose(false)}>{t("websites.cancel")}</Button>
          <Button disabled={busy || !file} onClick={() => void send()}>
            {t("websites.importDo")}
          </Button>
        </>
      }
    >
      <div className="stack">
        <p>{t("websites.importText")}</p>
        <Field label={t("websites.importFile")} error={error ?? undefined}>
          {(p) => (
            <input
              {...p}
              type="file"
              accept=".zip,.json,.txt,.csv"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              data-autofocus
            />
          )}
        </Field>
      </div>
    </Dialog>
  );
}
