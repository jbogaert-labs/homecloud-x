// De mappen met foto's (/fotos/mappen, zoals Folders in PhotoPrism): elke eigen map met foto's of
// video's direct erin, met de nieuwste als omslag. Een map opent de tijdlijn van alleen die map.

import { type JSX, useCallback, useEffect, useState } from "react";
import { useReloadOn } from "../../events";
import { errorText, t } from "../../i18n";
import { Link } from "../../links";
import { type RouteProps, useRestoreScroll } from "../../router";
import { EmptyState } from "../../ui/EmptyState";
import { Icon } from "../../ui/Icon";
import { PageTitle } from "../../ui/PageTitle";
import { Skeleton } from "../../ui/Spinner";
import { monthLabel } from "../api";
import { extraApi, PHOTOS_CHANGED, type PhotoFolder } from "./api";
import "../photos.css";
import "./extra.css";

export default function FoldersPage(_: RouteProps): JSX.Element {
  const [folders, setFolders] = useState<PhotoFolder[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setFolders((await extraApi.folders()).folders);
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);
  useReloadOn(
    (e) => e.type === "connected" || e.type === PHOTOS_CHANGED || e.type.startsWith("node."),
    () => void load(),
    1000,
  );
  useRestoreScroll(folders !== null);

  return (
    <main className="wide photo-folders">
      <PageTitle
        actions={
          <Link to="/fotos" className="btn">
            {t("photos_extra.nav.timeline")}
          </Link>
        }
      >
        {t("photos_extra.folders.title")}
      </PageTitle>
      {error && <p role="alert">{error}</p>}
      {folders === null && !error && <Skeleton />}
      {folders && folders.length === 0 && <EmptyState icon="folder" title={t("photos_extra.folders.empty")} />}
      {folders && folders.length > 0 && (
        <ul className="album-cards">
          {folders.map((f) => (
            <li key={f.id}>
              <Link to={`/fotos/map/${f.id}`} className="album-card">
                <span className="album-cover" aria-hidden="true">
                  {f.cover?.thumb ? (
                    <img src={f.cover.thumb} alt="" decoding="async" loading="lazy" />
                  ) : (
                    <Icon name="folder" size={32} />
                  )}
                </span>
                <span className="album-name">{f.name || t("photos_extra.folder.root")}</span>
                <span className="muted">
                  {t("photos_extra.folders.count", { n: f.count })} · {monthLabel(f.latest)}
                </span>
                {f.parent && <span className="muted">{t("photos_extra.folders.in", { name: f.parent })}</span>}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </main>
  );
}
