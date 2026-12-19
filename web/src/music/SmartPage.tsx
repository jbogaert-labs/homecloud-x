// /muziek/slim/:kind (18-12): een slimme afspeellijst helemaal (hooguit 200 nummers): meest
// gespeeld (?dagen= zoals op het tabblad Luisteren), lang niet gehoord of nieuw toegevoegd.
// Afspelen, aan de rij, of bewaren als gewone afspeellijst.

import { type JSX, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import { MUSIC_HOME } from "../media";
import { MediaGate } from "../media/Gate";
import type { RouteProps } from "../router";
import { useQueryParam } from "../router";
import NotFound from "../shellPages";
import { Button } from "../ui/Button";
import { EmptyState } from "../ui/EmptyState";
import { PageTitle } from "../ui/PageTitle";
import { Skeleton } from "../ui/Spinner";
import { parsePeriod, SmartActions, smartQueue, smartRows } from "./ListenPanel";
import { getSmart, SMART_KINDS, type SmartKind, type SmartList } from "./listens";
import { enqueueWithToast, TrackList, useMusicOwner, usePlayingNode } from "./parts";
import { player } from "./player";
import { totalMs } from "./tracks";

function Smart({ kind }: { kind: SmartKind }): JSX.Element {
  useMusicOwner();
  const [daysParam] = useQueryParam("dagen");
  const days = kind === "most_played" && daysParam !== null ? parsePeriod(daysParam) : 0;
  const [list, setList] = useState<SmartList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const playing = usePlayingNode();
  const gen = useRef(0);
  const load = useCallback(() => {
    const g = ++gen.current;
    getSmart(kind, { limit: 200, days }).then(
      (x) => {
        if (g !== gen.current) return;
        setList(x);
        setError(null);
      },
      (e: unknown) => g === gen.current && setError(errorText(e)),
    );
  }, [kind, days]);
  useEffect(load, [load]);
  const rows = useMemo(() => (list ? smartRows(list) : []), [list]);
  const back = `${MUSIC_HOME}?tab=luisteren`;
  const title = t(`music.listening.kinds.${kind}`);
  if (error) {
    return (
      <main className="music-page">
        <div role="alert" className="music-error">
          <p>{error}</p>
          <Button onClick={load}>{t("common.retry")}</Button>
        </div>
      </main>
    );
  }
  if (!list) {
    return (
      <main className="music-page">
        <Skeleton lines={4} />
      </main>
    );
  }
  const meta = [t("music.tracks.count", { n: list.items.length })];
  const ms = totalMs(list.items.map((x) => x.track));
  if (ms > 0) meta.push(fmt.duration(Math.round(ms / 1000)));
  return (
    <main className="music-page">
      <PageTitle
        actions={
          <>
            <SmartActions list={list} />
            <Link to={back} className="btn ghost">
              {t("music.listening.title")}
            </Link>
          </>
        }
      >
        {title}
      </PageTitle>
      <p className="muted">
        {t(`music.listening.kindText.${kind}`)} {meta.join(" · ")}
      </p>
      {!list.items.length && <EmptyState icon="list" title={t(`music.listening.kindEmpty.${kind}`)} />}
      {rows.length > 0 && (
        <TrackList
          rows={rows}
          label={title}
          playing={playing}
          onPlay={(i) => player.playItems(smartQueue(list), i)}
          menu={(i) => [
            {
              id: "queue",
              label: t("music.actions.queue"),
              icon: "list",
              onSelect: () => enqueueWithToast([smartQueue(list)[i]]),
            },
          ]}
        />
      )}
    </main>
  );
}

function SmartRoute({ params }: { params: Record<string, string> }): JSX.Element {
  const kind = params.kind ?? "";
  if (!(SMART_KINDS as readonly string[]).includes(kind)) return <NotFound params={params} />;
  return <Smart key={kind} kind={kind as SmartKind} />;
}

export default function SmartPage({ params }: RouteProps): JSX.Element {
  return <MediaGate params={params}>{() => <SmartRoute params={params} />}</MediaGate>;
}
