// De rij "Over deze foto" in het infopaneel (photos/extra, zoals PhotoPrism): titel en omschrijving
// bekijken en bewerken, de opnamedatum aanpassen (of terug naar de datum uit de foto), en
// archiveren of terugzetten. Alleen voor de eigenaar: GET /photos/{id}/info geeft van een ander
// 404, en dan toont de rij niets. Een eigen chunk met het gebied photos_extra.

import { type JSX, useEffect, useId, useState } from "react";
import { api } from "../../api";
import { errorText, fmt, t } from "../../i18n";
import { Button } from "../../ui/Button";
import { toast } from "../../ui/toast";
import type { InfoRowProps } from "../../viewer/infoRows";
import { DateDialog } from "./actions";
import { extraApi, type PhotoInfo, type PhotoInfoPatch } from "./api";
import { toLocalInput } from "./dates";
import "./extra.css";

export default function InfoRow({ item }: InfoRowProps): JSX.Element | null {
  const [info, setInfo] = useState<PhotoInfo | null>(null);
  const [editing, setEditing] = useState(false);
  const [dating, setDating] = useState(false);
  const [busy, setBusy] = useState(false);
  const headingId = useId();

  useEffect(() => {
    let live = true;
    setInfo(null);
    setEditing(false);
    extraApi.info(item.id).then(
      (got) => live && setInfo(got),
      () => live && setInfo(null),
    );
    return () => {
      live = false;
    };
  }, [item.id]);

  if (!info) return null;

  async function save(patch: PhotoInfoPatch, after?: () => void) {
    setBusy(true);
    try {
      setInfo(await extraApi.patch(item.id, patch));
      after?.();
      toast(t("photos_extra.info.saved"), { kind: "ok" });
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="photo-info-row" aria-labelledby={headingId}>
      <h4 id={headingId}>{t("photos_extra.info.heading")}</h4>
      {editing ? (
        <EditForm
          info={info}
          busy={busy}
          onCancel={() => setEditing(false)}
          onSave={(p) => save(p, () => setEditing(false))}
        />
      ) : (
        <>
          <p className={info.title ? "photo-info-title" : "photo-info-title muted"}>
            {info.title ?? t("photos_extra.info.noTitle")}
          </p>
          {info.caption && <p className="photo-info-caption">{info.caption}</p>}
          <Button icon="pen" variant="link" onClick={() => setEditing(true)}>
            {t("photos_extra.info.edit")}
          </Button>
        </>
      )}
      <dl>
        <div>
          <dt>{t("photos_extra.info.date")}</dt>
          <dd>
            {info.taken_at ? fmt.wallClock(info.taken_at) : "—"}
            {info.date_set && <span className="muted"> ({t("photos_extra.info.dateSet")})</span>}
          </dd>
        </div>
      </dl>
      <p className="photo-info-actions">
        <Button icon="calendar" variant="link" onClick={() => setDating(true)}>
          {t("photos_extra.select.date")}
        </Button>
        {info.date_set && (
          <Button variant="link" disabled={busy} onClick={() => void save({ reset_date: true })}>
            {t("photos_extra.info.resetDate")}
          </Button>
        )}
      </p>
      {info.raw && info.raw_name && (
        <p className="photo-info-actions">
          <span className="muted">{t("photos_extra.info.raw", { name: info.raw_name })}</span>
          <Button
            icon="download"
            variant="link"
            onClick={() => {
              const raw = info.raw as string;
              api.downloadUrl(raw).then(
                (url) => {
                  const a = document.createElement("a");
                  a.href = url;
                  a.download = info.raw_name ?? "";
                  a.rel = "noopener";
                  a.click();
                },
                (e: unknown) => toast(errorText(e), { kind: "error" }),
              );
            }}
          >
            {t("photos_extra.info.rawDownload")}
          </Button>
        </p>
      )}
      {info.archived && <p className="muted">{t("photos_extra.info.archived")}</p>}
      <p className="photo-info-actions">
        <Button
          icon={info.archived ? "restore" : "archive"}
          variant="link"
          disabled={busy}
          onClick={() => void save({ archived: !info.archived })}
        >
          {info.archived ? t("photos_extra.info.unarchive") : t("photos_extra.info.archive")}
        </Button>
      </p>
      {dating && (
        <DateDialog
          count={1}
          initial={toLocalInput(info.taken_at)}
          onClose={() => setDating(false)}
          onSave={async (change) => {
            setDating(false);
            if (change.taken_at) await save({ taken_at: change.taken_at });
            else if (change.shift_minutes) {
              const r = await extraApi
                .edit({ ids: [item.id], shift_minutes: change.shift_minutes })
                .catch((e: unknown) => {
                  toast(errorText(e), { kind: "error" });
                  return null;
                });
              if (r) setInfo(await extraApi.info(item.id));
            }
          }}
        />
      )}
    </section>
  );
}

function EditForm({
  info,
  busy,
  onCancel,
  onSave,
}: {
  info: PhotoInfo;
  busy: boolean;
  onCancel(): void;
  onSave(p: PhotoInfoPatch): void;
}): JSX.Element {
  const [title, setTitle] = useState(info.title ?? "");
  const [caption, setCaption] = useState(info.caption ?? "");
  const id = useId();
  return (
    <form
      className="photo-info-form"
      onSubmit={(e) => {
        e.preventDefault();
        onSave({ title, caption });
      }}
      onKeyDown={(e) => {
        // Niet de viewer: pijltjes en letters horen bij de velden
        e.stopPropagation();
        if (e.key === "Escape") onCancel();
      }}
    >
      <div className="field">
        <label htmlFor={`${id}-t`}>{t("photos_extra.info.title")}</label>
        <input
          id={`${id}-t`}
          type="text"
          maxLength={200}
          value={title}
          autoFocus
          onChange={(e) => setTitle(e.target.value)}
        />
      </div>
      <div className="field">
        <label htmlFor={`${id}-c`}>{t("photos_extra.info.caption")}</label>
        <textarea
          id={`${id}-c`}
          rows={4}
          maxLength={4000}
          value={caption}
          onChange={(e) => setCaption(e.target.value)}
        />
      </div>
      <p className="photo-info-actions">
        <Button type="submit" variant="primary" busy={busy}>
          {t("photos_extra.info.save")}
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          {t("photos_extra.info.cancel")}
        </Button>
      </p>
    </form>
  );
}
