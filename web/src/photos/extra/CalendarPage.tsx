// De kalender (/fotos/kalender, zoals in PhotoPrism): per jaar de maanden met foto's, elk met de
// nieuwste foto als omslag en het aantal. Een maand opent de tijdlijn op die maand (?maand=), het
// jaar het jaaroverzicht.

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
import { type CalendarYear, extraApi, PHOTOS_CHANGED } from "./api";
import "../photos.css";
import "./extra.css";

export default function CalendarPage(_: RouteProps): JSX.Element {
  const [years, setYears] = useState<CalendarYear[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setYears((await extraApi.calendar()).years);
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);
  useReloadOn(
    (e) => e.type === "connected" || e.type === PHOTOS_CHANGED,
    () => void load(),
    1000,
  );
  useRestoreScroll(years !== null);

  return (
    <main className="wide photo-calendar">
      <PageTitle
        actions={
          <Link to="/fotos" className="btn">
            {t("photos_extra.nav.timeline")}
          </Link>
        }
      >
        {t("photos_extra.calendar.title")}
      </PageTitle>
      {error && <p role="alert">{error}</p>}
      {years === null && !error && <Skeleton />}
      {years && years.length === 0 && <EmptyState icon="calendar" title={t("photos_extra.calendar.empty")} />}
      {years?.map((y) => (
        <section key={y.year} className="album-section" aria-labelledby={`jaar-${y.year}`}>
          <h2 id={`jaar-${y.year}`} className="photo-year-head">
            <span>{y.year}</span>
            <span className="muted">{t("photos_extra.calendar.count", { n: y.count })}</span>
            <Link to={`/fotos/jaar/${y.year}`} className="btn ghost">
              {t("photos_extra.calendar.review", { year: String(y.year) })}
            </Link>
          </h2>
          <ul className="album-cards photo-month-cards">
            {y.months.map((m) => (
              <li key={m.month}>
                <Link to={`/fotos?maand=${m.month}`} className="album-card">
                  <span className="album-cover" aria-hidden="true">
                    {m.cover?.thumb ? (
                      <img src={m.cover.thumb} alt="" decoding="async" loading="lazy" />
                    ) : (
                      <Icon name="photo" size={32} />
                    )}
                  </span>
                  <span className="album-name">{monthLabel(m.month)}</span>
                  <span className="muted">{t("photos_extra.calendar.count", { n: m.count })}</span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </main>
  );
}
