// Unix permissions of files and folders on a server (SFTP, FTP and NFS), like in FileZilla.

import { type FormEvent, type JSX, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { toast } from "../ui/toast";
import { bit, toggled } from "./mode";

const WHO = ["owner", "group", "others"] as const;
const WHAT = ["read", "write", "run"] as const;

export function ChmodDialog({
  connection,
  paths,
  mode: initial,
  folders,
  onClose,
  onDone,
}: {
  connection: string;
  paths: string[];
  mode: string | null;
  /** Is there a folder in the selection? */
  folders: boolean;
  onClose(): void;
  onDone(): void;
}): JSX.Element {
  const [mode, setMode] = useState(initial ?? "644");
  const [recursive, setRecursive] = useState(false);
  const [only, setOnly] = useState<"all" | "files" | "folders">("all");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const valid = /^[0-7]{3}$/.test(mode);

  async function save(e: FormEvent): Promise<void> {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await api.request<{ changed: number }>("POST", `/api/v1/extern/${connection}/chmod`, {
        paths,
        mode,
        recursive: folders && recursive,
        only: recursive ? only : "all",
      });
      toast(t("extern.chmod.done", { count: r.changed, n: r.changed }));
      onDone();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog title={t("extern.chmod.title", { count: paths.length, n: paths.length })} onClose={onClose} size="s">
      <form className="extern-form" onSubmit={(e) => void save(e)}>
        <table className="extern-chmod">
          <thead>
            <tr>
              <td />
              {WHAT.map((w) => (
                <th key={w} scope="col">
                  {t(`extern.chmod.${w}`)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {WHO.map((who, i) => (
              <tr key={who}>
                <th scope="row">{t(`extern.chmod.${who}`)}</th>
                {WHAT.map((what, j) => (
                  <td key={what}>
                    <input
                      type="checkbox"
                      aria-label={`${t(`extern.chmod.${who}`)}: ${t(`extern.chmod.${what}`)}`}
                      disabled={!valid}
                      checked={valid && bit(mode, i, j)}
                      onChange={() => setMode(toggled(mode, i, j))}
                    />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        <Field label={t("extern.chmod.number")}>
          {(p) => (
            <input
              {...p}
              className="extern-mode"
              inputMode="numeric"
              maxLength={3}
              pattern="[0-7]{3}"
              required
              value={mode}
              onChange={(e) => setMode(e.target.value)}
            />
          )}
        </Field>
        {folders && (
          <label className="check">
            <input type="checkbox" checked={recursive} onChange={(e) => setRecursive(e.target.checked)} />{" "}
            {t("extern.chmod.recursive")}
          </label>
        )}
        {folders && recursive && (
          <Field label={t("extern.chmod.only")}>
            {(p) => (
              <select {...p} value={only} onChange={(e) => setOnly(e.target.value as typeof only)}>
                {(["all", "files", "folders"] as const).map((o) => (
                  <option key={o} value={o}>
                    {t(`extern.chmod.${o}`)}
                  </option>
                ))}
              </select>
            )}
          </Field>
        )}
        {error && (
          <p role="alert" className="extern-error">
            {error}
          </p>
        )}
        <p className="row">
          <Button type="submit" variant="primary" busy={busy} disabled={!valid}>
            {t("extern.chmod.apply")}
          </Button>{" "}
          <Button variant="ghost" onClick={onClose}>
            {t("extern.cancel")}
          </Button>
        </p>
      </form>
    </Dialog>
  );
}
