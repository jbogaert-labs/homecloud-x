// Het jaaroverzicht (/fotos/jaar/:year, eigen idee bovenop PhotoPrism): hoeveel foto's en video's,
// op hoeveel dagen, per maand, de drukste dag, waar je was en met wie, en hoogtepunten (je
// favorieten eerst, verder verspreid over het jaar) met een diavoorstelling. Zonder jaar: het
// nieuwste jaar met foto's.

import { type JSX, Suspense, useEffect, useState } from "react";
import { errorText, fmt, t } from "../../i18n";
import { Link } from "../../links";
import { navigate, type RouteProps } from "../../router";
import { Button } from "../../ui/Button";
import { EmptyState } from "../../ui/EmptyState";
import { PageTitle } from "../../ui/PageTitle";
import { Skeleton } from "../../ui/Spinner";
import { Viewer } from "../../viewer";
import { monthLabel } from "../api";
import { extraApi, type YearReview } from "./api";
import { monthBars } from "./yearBars";
import "../photos.css";
import "./extra.css";

export default function YearPage({ params }: RouteProps): JSX.Element {
  const year = params.year ? Number(params.year) : null;
  const [review, setReview] = useState<YearReview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<{ index: number; slideshow: boolean } | null>(null);

  useEffect(() => {
    let live = true;
    setReview(null);
    setError(null);
    if (year === null) {
      // Het nieuwste jaar met foto's
      extraApi.calendar().then(
        (c) => live && navigate(`/fotos/jaar/${c.years[0]?.year ?? new Date().getFullYear()}`, { replace: true }),
        (e: unknown) => live && setError(errorText(e)),
      );
    } else {
      extraApi.year(year).then(
        (r) => live && setReview(r),
        (e: unknown) => live && setError(errorText(e)),
      );
    }
    return () => {
      live = false;
    };
  }, [year]);

  const prev = review?.years.find((y) => y < (year ?? 0));
  const next = [...(review?.years ?? [])].reverse().find((y) => y > (year ?? 0));
  return (
    <main className="wide photo-year">
      <PageTitle
        actions={
          <>
            {prev !== undefined && (
              <Link to={`/fotos/jaar/${prev}`} className="btn">
                ← {prev}
              </Link>
            )}
            {next !== undefined && (
              <Link to={`/fotos/jaar/${next}`} className="btn">
                {next} →
              </Link>
            )}
            <Link to="/fotos" className="btn">
              {t("photos_extra.nav.timeline")}
            </Link>
          </>
        }
      >
        {t("photos_extra.year.title", { year: year === null ? "" : String(year) })}
      </PageTitle>
      {error && <p role="alert">{error}</p>}
      {!review && !error && <Skeleton />}
      {review && review.total === 0 && (
        <EmptyState icon="calendar" title={t("photos_extra.year.empty", { year: String(review.year) })} />
      )}
      {review && review.total > 0 && (
        <>
          <ul className="year-stats">
            <li>
              <strong>{t("photos_extra.year.photos", { n: review.photos })}</strong>
            </li>
            {review.videos > 0 && <li>{t("photos_extra.year.videos", { n: review.videos })}</li>}
            <li>{t("photos_extra.year.days", { n: review.days })}</li>
            {review.countries > 0 && <li>{t("photos_extra.year.countries", { n: review.countries })}</li>}
            {review.favorites > 0 && <li>{t("photos_extra.year.favorites", { n: review.favorites })}</li>}
          </ul>
          {review.first && review.last && (
            <p className="muted">
              {t("photos_extra.year.span", { first: fmt.date(review.first), last: fmt.date(review.last) })}
            </p>
          )}

          <section className="year-section" aria-labelledby="jaar-maanden">
            <h2 id="jaar-maanden">{t("photos_extra.year.months")}</h2>
            <MonthChart review={review} />
            {review.busiest_day && (
              <p>
                <strong>{t("photos_extra.year.busiest")}:</strong>{" "}
                {t("photos_extra.year.busiestText", {
                  day: fmt.date(`${review.busiest_day.key}T12:00:00Z`, "long"),
                  count: t("photos_extra.year.photos", { n: review.busiest_day.count }),
                })}
              </p>
            )}
          </section>

          {(review.places.length > 0 || review.people.length > 0) && (
            <div className="year-columns">
              {review.places.length > 0 && (
                <section className="year-section" aria-labelledby="jaar-plaatsen">
                  <h2 id="jaar-plaatsen">{t("photos_extra.year.places")}</h2>
                  <ol className="year-list">
                    {review.places.map((p) => (
                      <li key={p.id}>
                        <span>
                          {p.name} <span className="muted">({p.country})</span>
                        </span>
                        <span className="muted">{t("photos_extra.year.photos", { n: p.count })}</span>
                      </li>
                    ))}
                  </ol>
                </section>
              )}
              {review.people.length > 0 && (
                <section className="year-section" aria-labelledby="jaar-personen">
                  <h2 id="jaar-personen">{t("photos_extra.year.people")}</h2>
                  <ol className="year-list">
                    {review.people.map((p) => (
                      <li key={p.id}>
                        <Link to={`/fotos/personen/${p.id}`}>{p.name}</Link>
                        <span className="muted">{t("photos_extra.year.photos", { n: p.count })}</span>
                      </li>
                    ))}
                  </ol>
                </section>
              )}
            </div>
          )}

          {review.highlights.length > 0 && (
            <section className="year-section" aria-labelledby="jaar-hoogtepunten">
              <h2 id="jaar-hoogtepunten" className="photo-year-head">
                <span>{t("photos_extra.year.highlights")}</span>
                <Button icon="play" onClick={() => setOpen({ index: 0, slideshow: true })}>
                  {t("photos_extra.year.slideshow")}
                </Button>
              </h2>
              <p className="muted">{t("photos_extra.year.highlightsHint")}</p>
              <ul className="year-highlights">
                {review.highlights.map((h, i) => (
                  <li key={h.id}>
                    <button
                      type="button"
                      className="year-highlight"
                      aria-label={t("photos.cell.photo", { name: h.name, date: fmt.wallClock(h.taken_at) })}
                      onClick={() => setOpen({ index: i, slideshow: false })}
                    >
                      {h.thumb ? <img src={h.thumb} alt="" decoding="async" loading="lazy" /> : null}
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {open && (
            <Suspense fallback={null}>
              <Viewer
                items={review.highlights}
                index={open.index}
                slideshow={open.slideshow}
                onIndexChange={(index) => setOpen((o) => (o ? { ...o, index } : o))}
                onClose={() => setOpen(null)}
              />
            </Suspense>
          )}
        </>
      )}
    </main>
  );
}

/** Eén reeks: staafjes per maand (hoogte = aantal), het getal erboven bij de hoogste; de titel van
 * elk staafje en een verborgen tabel voor wie niet kijkt. */
function MonthChart({ review }: { review: YearReview }): JSX.Element {
  const bars = monthBars(review.year, review.months);
  return (
    <figure className="year-chart">
      <div className="year-bars" aria-hidden="true">
        {bars.map((b) => (
          <div key={b.month} className="year-bar" title={`${monthLabel(b.month)}: ${b.count}`}>
            <span className="year-bar-value">{b.peak ? b.count : ""}</span>
            <span className="year-bar-fill" style={{ height: `${b.share * 100}%` }} />
            <span className="year-bar-label">{b.short}</span>
          </div>
        ))}
      </div>
      <table className="sr-only">
        <caption>{t("photos_extra.year.months")}</caption>
        <tbody>
          {bars.map((b) => (
            <tr key={b.month}>
              <th scope="row">{monthLabel(b.month)}</th>
              <td>{b.count}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </figure>
  );
}
