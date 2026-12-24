// A folder on the server next to a folder in Files: what is missing or different, and bringing
// that over in one direction through the queue.

import { type JSX, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, fmt, t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { Icon } from "../ui/Icon";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import { type Difference, itemsFor, outdated, possible } from "./compare";
import { enqueue, type OnExists } from "./transfers";

interface Result {
  items: Difference[];
  same: number;
  truncated: boolean;
  readonly: boolean;
}

export function CompareDialog({
  connection,
  path,
  folder,
  onExists,
  onClose,
}: {
  connection: string;
  path: string;
  folder: { id: string; name: string };
  onExists: OnExists;
  onClose(): void;
}): JSX.Element {
  const [by, setBy] = useState<"size" | "time">("size");
  const [subfolders, setSubfolders] = useState(true);
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [chosen, setChosen] = useState<ReadonlySet<string>>(new Set());
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let current = true;
    setResult(null);
    setError(null);
    setChosen(new Set());
    api
      .request<Result>("POST", `/api/v1/extern/${connection}/compare`, { path, folder_id: folder.id, by, subfolders })
      .then(
        (r) => current && setResult(r),
        (e) => current && setError(errorText(e)),
      );
    return () => {
      current = false;
    };
  }, [connection, path, folder.id, by, subfolders]);

  const items = result?.items ?? [];
  const picked = items.filter((d) => chosen.has(d.path));
  const down = picked.filter((d) => possible(d, "down"));
  const up = result?.readonly ? [] : picked.filter((d) => possible(d, "up"));

  async function copy(direction: "up" | "down", list: Difference[]): Promise<void> {
    setBusy(true);
    try {
      // Chosen here because it differs: skipping or renaming what exists would undo the choice
      await enqueue(
        connection,
        direction,
        itemsFor(list, direction),
        onExists === "different" ? "different" : "overwrite",
      );
      toast(t("extern.queued", { count: list.length, n: list.length }));
      onClose();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
      setBusy(false);
    }
  }

  function toggle(p: string): void {
    setChosen((s) => {
      const n = new Set(s);
      if (!n.delete(p)) n.add(p);
      return n;
    });
  }

  return (
    <Dialog title={t("extern.compare.title", { name: folder.name || t("extern.compare.home") })} onClose={onClose} size="l">
      <div className="extern-compare">
        <div className="extern-compare-options">
          <Field label={t("extern.compare.by")}>
            {(p) => (
              <select {...p} value={by} onChange={(e) => setBy(e.target.value as "size" | "time")}>
                <option value="size">{t("extern.compare.size")}</option>
                <option value="time">{t("extern.compare.time")}</option>
              </select>
            )}
          </Field>
          <label className="check">
            <input type="checkbox" checked={subfolders} onChange={(e) => setSubfolders(e.target.checked)} />{" "}
            {t("extern.compare.subfolders")}
          </label>
        </div>
        {error && <p role="alert">{error}</p>}
        {!result && !error && (
          <p role="status">
            <Spinner inline /> {t("extern.compare.busy")}
          </p>
        )}
        {result && (
          <>
            <p role="status">
              {items.length === 0 ? `${t("extern.compare.none")} ` : ""}
              {t("extern.compare.same", { count: result.same, n: fmt.number(result.same) })}
            </p>
            {items.length > 0 && (
              <>
                <p className="row">
                  <Button
                    onClick={() => setChosen(new Set(items.filter((d) => outdated(d, "down")).map((d) => d.path)))}
                  >
                    {t("extern.compare.missingHere")}
                  </Button>{" "}
                  {!result.readonly && (
                    <Button
                      onClick={() => setChosen(new Set(items.filter((d) => outdated(d, "up")).map((d) => d.path)))}
                    >
                      {t("extern.compare.missingThere")}
                    </Button>
                  )}
                </p>
                <ul className="extern-differences">
                  {items.map((d) => (
                    <li key={d.path}>
                      <label>
                        <input
                          type="checkbox"
                          disabled={d.state === "kind"}
                          checked={chosen.has(d.path)}
                          onChange={() => toggle(d.path)}
                        />
                        <Icon name={d.is_dir ? "folder" : "file"} size={20} />
                        <span className="extern-transfer-main">
                          <span className="extern-transfer-name">{d.path}</span>
                          <span className="muted">
                            {t(`extern.compare.${d.state}`)}
                            {d.newer
                              ? ` · ${t(d.newer === "server" ? "extern.compare.newerServer" : "extern.compare.newerFiles")}`
                              : ""}
                            {!d.is_dir && d.server
                              ? ` · ${t("extern.compare.onServer")}: ${fmt.bytes(d.server.size)}`
                              : ""}
                            {!d.is_dir && d.files
                              ? ` · ${t("extern.compare.inFiles")}: ${fmt.bytes(d.files.size)}`
                              : ""}
                          </span>
                        </span>
                      </label>
                    </li>
                  ))}
                </ul>
                {result.truncated && <p className="muted">{t("extern.compare.truncated")}</p>}
                <p className="row">
                  <Button
                    variant="primary"
                    icon="download"
                    disabled={busy || down.length === 0}
                    onClick={() => void copy("down", down)}
                  >
                    {t("extern.compare.toFiles", { count: down.length, n: down.length })}
                  </Button>{" "}
                  {!result.readonly && (
                    <Button
                      variant="primary"
                      icon="upload"
                      disabled={busy || up.length === 0}
                      onClick={() => void copy("up", up)}
                    >
                      {t("extern.compare.toServer", { count: up.length, n: up.length })}
                    </Button>
                  )}
                </p>
              </>
            )}
          </>
        )}
      </div>
    </Dialog>
  );
}
