// /b/<token> (plugin bladwijzers): the links of a folder with a public link, without logging in.

import { type JSX, useCallback, useEffect, useState } from "react";
import { ApiError, errorFromBody } from "../api";
import { errorText, t } from "../i18n";
import { markReady } from "../perf";
import { type RouteProps, usePath } from "../router";
import { Button } from "../ui/Button";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { hostOf, safeUrl } from "../websites/util";
import "./bookmarks.css";
import { API } from "./util";

interface Item {
  url: string;
  title: string;
  note: string;
  tags: string[];
}
interface Page {
  name: string;
  items: Item[];
  total: number;
  more: boolean;
}

async function fetchPage(token: string, offset: number): Promise<Page> {
  let res: Response;
  try {
    // The token in the body, so it does not end up in an access log
    res = await fetch(`${API}/publiek`, {
      method: "POST",
      credentials: "omit",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token, offset }),
    });
  } catch {
    throw new ApiError(0, "Geen verbinding", "network");
  }
  const body: unknown = await res.json().catch(() => null);
  if (!res.ok) throw errorFromBody(res.status, body);
  return body as Page;
}

export default function PublicBookmarks(_: RouteProps): JSX.Element {
  const token = /^\/b\/([^/]+)/.exec(usePath())?.[1] ?? "";
  const [page, setPage] = useState<Page | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(
    async (offset: number) => {
      try {
        const next = await fetchPage(token, offset);
        setPage((old) => (offset && old ? { ...next, items: [...old.items, ...next.items] } : next));
      } catch (e) {
        setError(
          e instanceof ApiError && (e.status === 404 || e.status === 422) ? t("bladwijzers.publicGone") : errorText(e),
        );
      } finally {
        markReady("app");
      }
    },
    [token],
  );
  useEffect(() => {
    void load(0);
  }, [load]);

  return (
    <main className="bm-public">
      <PageTitle>{page?.name ?? t("bladwijzers.title")}</PageTitle>
      {error && <p role="alert">{error}</p>}
      {!page && !error && <Spinner />}
      {page && (
        <p className="muted">{page.total ? t("bladwijzers.count", { n: page.total }) : t("bladwijzers.publicEmpty")}</p>
      )}
      <ul className="bm-list">
        {page?.items.map((b) => {
          const link = safeUrl(b.url);
          return (
            <li key={b.url} className="bm-row">
              <div className="bm-text">
                {link && (
                  <a className="bm-title" href={link} target="_blank" rel="noopener noreferrer">
                    {b.title || hostOf(b.url)}
                  </a>
                )}
                <small className="muted">{hostOf(b.url)}</small>
                {b.note && <p className="bm-note">{b.note}</p>}
                {b.tags.length > 0 && (
                  <span className="bm-tags">
                    {b.tags.map((tag) => (
                      <span className="bm-tag" key={tag}>
                        {tag}
                      </span>
                    ))}
                  </span>
                )}
              </div>
            </li>
          );
        })}
      </ul>
      {page?.more && <Button onClick={() => void load(page.items.length)}>{t("bladwijzers.more")}</Button>}
    </main>
  );
}
