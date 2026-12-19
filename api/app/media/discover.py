"""Media zoals Plex (19-12): filters, Op mijn lijst, Meer zoals dit, Verras me en de
kijkgeschiedenis met een jaaroverzicht.

- Genres, score en makers komen uit `media_facts` (TMDB, gevuld door de ronde van
  app/arr/facts.py, migratie 0070). Alleen films en series die aan TMDB gekoppeld zijn, hebben
  ze; zonder sleutel van TMDB blijven filters op genre en persoon leeg en is "Meer zoals dit"
  er niet.
- Op mijn lijst (`media_watchlist`) is per gebruiker en profiel, net als de voortgang. Een film
  die je gezien hebt, valt er bij het lezen vanzelf af (zoals bij Plex); een serie blijft staan
  tot je alle afleveringen zag.
- Alles gaat via `items.Reader`: wat de vrager niet (meer) ziet, of wat boven het kinderslot
  van het profiel ligt, komt nergens in voor.
"""

from __future__ import annotations

import datetime as dt
import random
import uuid
from collections import Counter
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import case, delete, exists, func, not_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import errors
from app.arr.facts import tmdb_number
from app.media import errors as media_errors
from app.media.library import get_seen
from app.media.library import seen as seen_libraries
from app.media.types import Card, CardPage
from app.models import (
    MediaFacts,
    MediaItem,
    MediaProbe,
    MediaShow,
    MediaWatchlist,
    Node,
    PlaybackState,
)

WATCHLIST_MAX = 500
SIMILAR = 20
GENRES_MAX = 60
SURPRISE_POOL = 400
HISTORY_PAGE = 60
Key = tuple[str, str]  # (movie | tv, tmdb-id)
WatchedFilter = Literal["unwatched", "watched", "progress"]


# --- typen van de API ---------------------------------------------------------------------------


class Person(BaseModel):
    name: str
    job: Literal["director", "creator", "cast"]


class About(BaseModel):
    """GET …/items/{id}/about en …/shows/{id}/about: wat Plex bij een titel toont en de pagina
    van media nog niet had. Zonder TMDB: lege genres en people, rating None."""

    genres: list[str] = Field(default_factory=list)
    rating: float | None = None
    people: list[Person] = Field(default_factory=list)
    on_watchlist: bool = False
    similar: list[Card] = Field(default_factory=list)


class GenreCount(BaseModel):
    name: str
    count: int


class WatchlistState(BaseModel):
    on_watchlist: bool


class HistoryStats(BaseModel):
    """GET /api/v1/media/history/stats?year=: het jaaroverzicht van kijken (eigen idee, zoals
    Year in Review van Plex). hours: de duur van wat je zag, afgerond op een half uur."""

    year: int
    movies: int = 0
    episodes: int = 0
    videos: int = 0
    hours: float = 0.0
    top_genres: list[GenreCount] = Field(default_factory=list)
    top_shows: list[GenreCount] = Field(default_factory=list)
    busiest_month: int | None = None


class HomeMore(BaseModel):
    """GET /api/v1/media/home/more: de rijen die Plex op de start heeft en /media/home niet,
    apart zodat de start even snel blijft."""

    watchlist: list[Card] = Field(default_factory=list)
    top_rated: list[Card] = Field(default_factory=list)
    because_title: str | None = None
    because: list[Card] = Field(default_factory=list)


# --- de feiten van TMDB --------------------------------------------------------------------------


def item_key(item: MediaItem) -> Key | None:
    if item.kind != "movie" or item.extra is not None:
        return None
    n = tmdb_number(item.ids)
    return ("movie", n) if n else None


def show_key(show: MediaShow) -> Key | None:
    n = tmdb_number(show.ids)
    return ("tv", n) if n else None


async def facts_of(session: AsyncSession, keys: set[Key]) -> dict[Key, MediaFacts]:
    if not keys:
        return {}
    out: dict[Key, MediaFacts] = {}
    numbers = list({n for _, n in keys})
    for start in range(0, len(numbers), 500):
        rows = await session.scalars(
            select(MediaFacts).where(MediaFacts.tmdb_id.in_(numbers[start : start + 500]))
        )
        out.update({(f.kind, f.tmdb_id): f for f in rows if (f.kind, f.tmdb_id) in keys})
    return out


def _fold(text: str) -> str:
    return " ".join(text.split()).casefold()


def _people(facts: MediaFacts | None) -> list[dict[str, str]]:
    rows = facts.people if facts is not None and isinstance(facts.people, list) else []
    return [p for p in rows if isinstance(p, dict) and p.get("name") and p.get("job")]


def _genres(facts: MediaFacts | None) -> list[str]:
    rows = facts.genres if facts is not None and isinstance(facts.genres, list) else []
    return [g for g in rows if isinstance(g, str) and g]


async def matching_numbers(
    session: AsyncSession, kind: str, genre: str | None, person: str | None
) -> list[str]:
    """De TMDB-id's (kind movie of tv) met dit genre en deze persoon (hoofdletters maken niet
    uit). In Python: media_facts is één rij per titel, ook in een grote bibliotheek klein."""
    want_genre = _fold(genre) if genre else None
    want_person = _fold(person) if person else None
    out: list[str] = []
    rows = await session.execute(
        select(MediaFacts.tmdb_id, MediaFacts.genres, MediaFacts.people).where(
            MediaFacts.kind == kind
        )
    )
    for number, genres, people in rows:
        if want_genre and want_genre not in {_fold(g) for g in genres or [] if isinstance(g, str)}:
            continue
        if want_person and want_person not in {
            _fold(str(p.get("name", ""))) for p in people or [] if isinstance(p, dict)
        }:
            continue
        out.append(number)
    return out


# --- filters op de lijst van een bibliotheek ----------------------------------------------------


@dataclass
class Filters:
    """De filters van GET /libraries/{id}/items (zoals de filterbalk van Plex)."""

    genre: str | None = None
    person: str | None = None
    watched: WatchedFilter | None = None
    decade: int | None = None

    def any(self) -> bool:
        return bool(self.genre or self.person or self.watched or self.decade is not None)


def _state(user_id: uuid.UUID, profile: str, node_id: Any, *extra: Any):
    return exists().where(
        PlaybackState.user_id == user_id,
        PlaybackState.profile == profile,
        PlaybackState.node_id == node_id,
        *extra,
    )


async def filter_items(query: Any, session: AsyncSession, reader: Any, f: Filters) -> Any:
    """De filters op een select(MediaItem) (films en video's)."""
    if f.genre or f.person:
        numbers = await matching_numbers(session, "movie", f.genre, f.person)
        query = query.where(MediaItem.ids["tmdb"].as_string().in_(numbers or ["-"]))
    if f.decade is not None:
        query = query.where(MediaItem.year >= f.decade, MediaItem.year <= f.decade + 9)
    user, profile = reader.user.id, reader.profile
    if f.watched == "watched":
        query = query.where(_state(user, profile, MediaItem.node_id, PlaybackState.watched))
    elif f.watched == "unwatched":
        query = query.where(not_(_state(user, profile, MediaItem.node_id, PlaybackState.watched)))
    elif f.watched == "progress":
        query = query.where(
            _state(
                user,
                profile,
                MediaItem.node_id,
                PlaybackState.watched.is_(False),
                PlaybackState.position_ms > 0,
            )
        )
    return query


async def filter_shows(query: Any, session: AsyncSession, reader: Any, f: Filters) -> Any:
    """De filters op een select(MediaShow). Gezien: alle afleveringen; niet gezien: minstens
    één aflevering nog niet; bezig: een deel gezien, een deel niet."""
    if f.genre or f.person:
        numbers = await matching_numbers(session, "tv", f.genre, f.person)
        query = query.where(MediaShow.ids["tmdb"].as_string().in_(numbers or ["-"]))
    if f.decade is not None:
        query = query.where(MediaShow.year >= f.decade, MediaShow.year <= f.decade + 9)
    if f.watched:
        user, profile = reader.user.id, reader.profile
        ep = MediaItem.__table__.alias("ep")
        seen = _state(user, profile, ep.c.node_id, PlaybackState.watched)
        open_ = exists().where(
            ep.c.show_id == MediaShow.id,
            ep.c.present.is_(True),
            ep.c.kind == "episode",
            not_(seen),
        )
        done = exists().where(
            ep.c.show_id == MediaShow.id, ep.c.present.is_(True), ep.c.kind == "episode", seen
        )
        if f.watched == "watched":
            query = query.where(not_(open_), done)
        elif f.watched == "unwatched":
            query = query.where(open_)
        else:
            query = query.where(open_, done)
    return query


async def genres(reader: Any, library_id: uuid.UUID) -> list[GenreCount]:
    """De genres in een bibliotheek met hun aantal (voor de filterknop), het meest eerst."""
    seen = await get_seen(reader.session, reader.user, library_id)
    session = reader.session
    if seen.library.kind == "shows":
        ids = await session.scalars(select(MediaShow.ids).where(MediaShow.library_id == library_id))
        keys = {("tv", n) for i in ids if (n := tmdb_number(i))}
    elif seen.library.kind == "movies":
        ids = await session.scalars(
            select(MediaItem.ids).where(
                MediaItem.library_id == library_id,
                MediaItem.present.is_(True),
                MediaItem.kind == "movie",
                MediaItem.extra.is_(None),
            )
        )
        keys = {("movie", n) for i in ids if (n := tmdb_number(i))}
    else:
        return []
    count: Counter[str] = Counter()
    for f in (await facts_of(session, keys)).values():
        count.update(set(_genres(f)))
    return [GenreCount(name=g, count=n) for g, n in count.most_common(GENRES_MAX)]


# --- Op mijn lijst --------------------------------------------------------------------------------


def _who(reader: Any) -> tuple[uuid.UUID, str]:
    return reader.user.id, reader.profile


async def _target(reader: Any, kind: str, target: uuid.UUID) -> None:
    """404 als de vrager dit item of deze serie niet ziet."""
    from app.media import items as media_items

    if kind == "item":
        item, _, _ = await media_items.visible_item(reader, target)
        if item.kind not in ("movie", "video", "episode") or item.extra is not None:
            raise errors.fail(404, "not_found", "Niet gevonden")
        return
    show = await reader.session.get(MediaShow, target)
    if show is None or not await reader.visible_shows([show]):
        raise errors.fail(404, "not_found", "Niet gevonden")
    await get_seen(reader.session, reader.user, show.library_id)


async def on_watchlist(reader: Any, kind: str, target: uuid.UUID) -> bool:
    user, profile = _who(reader)
    row = await reader.session.get(MediaWatchlist, (user, profile, kind, target))
    return row is not None


async def watchlist_set(reader: Any, kind: str, target: uuid.UUID, on: bool) -> bool:
    user, profile = _who(reader)
    session = reader.session
    if on:
        await _target(reader, kind, target)
        if await session.get(MediaWatchlist, (user, profile, kind, target)) is None:
            total = await session.scalar(
                select(func.count())
                .select_from(MediaWatchlist)
                .where(MediaWatchlist.user_id == user, MediaWatchlist.profile == profile)
            )
            if (total or 0) >= WATCHLIST_MAX:
                raise media_errors.watchlist_full(WATCHLIST_MAX)
            session.add(MediaWatchlist(user_id=user, profile=profile, kind=kind, target=target))
    else:
        await session.execute(
            delete(MediaWatchlist).where(
                MediaWatchlist.user_id == user,
                MediaWatchlist.profile == profile,
                MediaWatchlist.kind == kind,
                MediaWatchlist.target == target,
            )
        )
    await session.commit()
    return on


async def watchlist(reader: Any, limit: int = WATCHLIST_MAX) -> list[Card]:
    """Op mijn lijst, het laatst toegevoegd eerst. Gezien (een film, of alle afleveringen van
    een serie) of weg: valt er hier af."""
    user, profile = _who(reader)
    session = reader.session
    rows = list(
        await session.scalars(
            select(MediaWatchlist)
            .where(MediaWatchlist.user_id == user, MediaWatchlist.profile == profile)
            .order_by(MediaWatchlist.added_at.desc())
        )
    )
    if not rows:
        return []
    libraries = {s.library.id for s in await seen_libraries(session, reader.user)}
    item_ids = [r.target for r in rows if r.kind == "item"]
    show_ids = [r.target for r in rows if r.kind == "show"]
    items: dict[uuid.UUID, MediaItem] = {}
    if item_ids:
        found = await session.scalars(
            select(MediaItem).where(
                MediaItem.node_id.in_(item_ids),
                MediaItem.present.is_(True),
                MediaItem.library_id.in_(libraries),
            )
        )
        items = {i.node_id: i for i in await reader.visible(list(found))}
    shows: dict[uuid.UUID, MediaShow] = {}
    if show_ids:
        found_shows = await session.scalars(
            select(MediaShow).where(MediaShow.id.in_(show_ids), MediaShow.library_id.in_(libraries))
        )
        shows = {s.id: s for s in await reader.visible_shows(list(found_shows))}
    item_cards = {c.node_id: c for c in await reader.cards(list(items.values()))}
    show_cards = {c.show_id: c for c in await reader.show_cards(list(shows.values()))}
    finished = await _finished_shows(reader, list(shows))
    gone: list[MediaWatchlist] = []
    out: list[Card] = []
    for r in rows:
        card = item_cards.get(r.target) if r.kind == "item" else show_cards.get(r.target)
        if card is None:
            continue  # niet te zien (nu): blijft staan, misschien komt het terug
        if (r.kind == "item" and card.watched) or (r.kind == "show" and r.target in finished):
            gone.append(r)
            continue
        if len(out) < limit:
            out.append(card)
    for r in gone:
        await session.delete(r)
    if gone:
        await session.commit()
    return out


async def _finished_shows(reader: Any, show_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    """De series waarvan de vrager alle (aanwezige) afleveringen zag."""
    if not show_ids:
        return set()
    user, profile = _who(reader)
    seen = _state(user, profile, MediaItem.node_id, PlaybackState.watched)
    rows = await reader.session.execute(
        select(
            MediaItem.show_id,
            func.count(),
            func.sum(case((seen, 1), else_=0)),
        )
        .where(
            MediaItem.show_id.in_(show_ids),
            MediaItem.present.is_(True),
            MediaItem.kind == "episode",
        )
        .group_by(MediaItem.show_id)
    )
    return {sid for sid, total, done in rows if total and (done or 0) >= total}


# --- Meer zoals dit -----------------------------------------------------------------------------


def _score(a: MediaFacts, b: MediaFacts) -> float:
    """Hoe veel lijkt b op a: gedeelde genres (Jaccard) en gedeelde regie of acteurs, met een
    klein beetje van de score van TMDB om gelijke stand te breken."""
    ga, gb = set(_genres(a)), set(_genres(b))
    genre = len(ga & gb) / len(ga | gb) if ga and gb else 0.0
    pa = {(p["job"] != "cast", _fold(p["name"])) for p in _people(a)}
    pb = {(p["job"] != "cast", _fold(p["name"])) for p in _people(b)}
    shared = pa & pb
    makers = sum(0.6 if crew else 0.25 for crew, _ in shared)
    if genre == 0 and not shared:
        return 0.0
    return genre * 2 + min(makers, 1.5) + (b.rating or 0) / 100


async def _visible_libraries(reader: Any, kind: str) -> list[uuid.UUID]:
    return [s.library.id for s in await seen_libraries(reader.session, reader.user)
            if s.library.kind == kind]  # fmt: skip


async def similar_movies(reader: Any, base: MediaFacts, skip: uuid.UUID | None) -> list[Card]:
    session = reader.session
    libraries = await _visible_libraries(reader, "movies")
    if not libraries:
        return []
    rows = list(
        await session.scalars(
            select(MediaItem).where(
                MediaItem.library_id.in_(libraries),
                MediaItem.present.is_(True),
                MediaItem.kind == "movie",
                MediaItem.extra.is_(None),
            )
        )
    )
    keyed = {i.node_id: k for i in rows if i.node_id != skip and (k := item_key(i))}
    facts = await facts_of(session, set(keyed.values()))
    scored: list[tuple[float, MediaItem]] = []
    seen_keys: set[Key] = {("movie", base.tmdb_id)}
    for i in rows:
        k = keyed.get(i.node_id)
        if k is None or k in seen_keys or k not in facts:
            continue
        s = _score(base, facts[k])
        if s > 0.5:
            seen_keys.add(k)
            scored.append((s, i))
    scored.sort(key=lambda x: (-x[0], x[1].sort_title))
    picked = await reader.visible([i for _, i in scored[: SIMILAR * 2]])
    cards = await reader.cards(picked[:SIMILAR])
    # Wat je al zag achteraan, zoals Plex
    return sorted(cards, key=lambda c: c.watched)


async def similar_shows(reader: Any, base: MediaFacts, skip: uuid.UUID | None) -> list[Card]:
    session = reader.session
    libraries = await _visible_libraries(reader, "shows")
    if not libraries:
        return []
    rows = list(await session.scalars(select(MediaShow).where(MediaShow.library_id.in_(libraries))))
    keyed = {s.id: k for s in rows if s.id != skip and (k := show_key(s))}
    facts = await facts_of(session, set(keyed.values()))
    scored = []
    for s in rows:
        k = keyed.get(s.id)
        if k is None or k not in facts or k == ("tv", base.tmdb_id):
            continue
        score = _score(base, facts[k])
        if score > 0.5:
            scored.append((score, s))
    scored.sort(key=lambda x: (-x[0], x[1].sort_title))
    picked = await reader.visible_shows([s for _, s in scored[: SIMILAR * 2]])
    return await reader.show_cards(picked[:SIMILAR])


def _about(facts: MediaFacts | None) -> About:
    return About(
        genres=_genres(facts),
        rating=facts.rating if facts is not None else None,
        people=[
            Person(name=p["name"], job=p["job"])
            for p in _people(facts)
            if p["job"] in ("director", "creator", "cast")
        ],  # fmt: skip
    )


async def about_item(reader: Any, node_id: uuid.UUID) -> About:
    from app.media import items as media_items

    item, _, _ = await media_items.visible_item(reader, node_id)
    if item.kind == "episode" and item.show_id is not None:
        return await about_show(reader, item.show_id, similar=False)
    key = item_key(item)
    facts = (await facts_of(reader.session, {key})).get(key) if key else None
    out = _about(facts)
    if item.extra is None and item.kind in ("movie", "video"):
        out.on_watchlist = await on_watchlist(reader, "item", node_id)
    if facts is not None:
        out.similar = await similar_movies(reader, facts, item.node_id)
    return out


async def about_show(reader: Any, show_id: uuid.UUID, *, similar: bool = True) -> About:
    show = await reader.session.get(MediaShow, show_id)
    if show is None:
        raise errors.fail(404, "not_found", "Niet gevonden")
    await get_seen(reader.session, reader.user, show.library_id)
    key = show_key(show)
    facts = (await facts_of(reader.session, {key})).get(key) if key else None
    out = _about(facts)
    out.on_watchlist = await on_watchlist(reader, "show", show_id)
    if facts is not None and similar:
        out.similar = await similar_shows(reader, facts, show.id)
    return out


# --- Verras me (eigen idee) -----------------------------------------------------------------------


async def _durations(session: AsyncSession, node_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    out: dict[uuid.UUID, int] = {}
    for start in range(0, len(node_ids), 500):
        rows = await session.execute(
            select(Node.id, MediaProbe.duration_ms)
            .join(MediaProbe, MediaProbe.blob_sha == Node.blob_id)
            .where(Node.id.in_(node_ids[start : start + 500]))
        )
        out.update({n: d for n, d in rows if d})
    return out


async def surprise(
    reader: Any,
    library_id: uuid.UUID | None,
    genre: str | None,
    max_minutes: int | None,
    unwatched: bool,
    rng: random.Random | None = None,
) -> Card | None:
    """Eén willekeurige film die past: in deze bibliotheek (of alle filmbibliotheken), met dit
    genre, niet langer dan max_minutes (zodat hij uit is voor je gaat slapen) en, standaard, nog
    niet gezien. None als niets past."""
    session = reader.session
    if library_id is not None:
        seen = await get_seen(session, reader.user, library_id)
        libraries = [seen.library.id] if seen.library.kind == "movies" else []
    else:
        libraries = await _visible_libraries(reader, "movies")
    if not libraries:
        return None
    query = select(MediaItem).where(
        MediaItem.library_id.in_(libraries),
        MediaItem.present.is_(True),
        MediaItem.kind == "movie",
        MediaItem.extra.is_(None),
        # Van een film in delen telt alleen het eerste deel
        (MediaItem.part.is_(None)) | (MediaItem.part == 1),
    )
    query = await filter_items(
        query, session, reader, Filters(genre=genre, watched="unwatched" if unwatched else None)
    )
    pool = list(await session.scalars(query.order_by(func.random()).limit(SURPRISE_POOL)))
    if max_minutes is not None and pool:
        lengths = await _durations(session, [i.node_id for i in pool])
        pool = [i for i in pool if 0 < lengths.get(i.node_id, 0) <= max_minutes * 60_000]
    (rng or random).shuffle(pool)
    for start in range(0, len(pool), 20):
        ok = await reader.visible(pool[start : start + 20])
        if ok:
            return (await reader.cards(ok[:1]))[0]
    return None


# --- geschiedenis en jaaroverzicht -------------------------------------------------------------


async def history(reader: Any, before: dt.datetime | None, limit: int = HISTORY_PAGE) -> CardPage:
    """Wat je zag, het laatst eerst (zoals Plex Geschiedenis): films, afleveringen en video's
    met watched_at. next: de tijd van de laatste kaart (ISO), voor de volgende pagina."""
    user, profile = _who(reader)
    query = (
        select(MediaItem, PlaybackState.watched_at)
        .join(PlaybackState, PlaybackState.node_id == MediaItem.node_id)
        .where(
            PlaybackState.user_id == user,
            PlaybackState.profile == profile,
            PlaybackState.watched.is_(True),
            PlaybackState.watched_at.is_not(None),
            MediaItem.present.is_(True),
            MediaItem.kind.in_(("movie", "episode", "video")),
        )
    )
    if before is not None:
        query = query.where(PlaybackState.watched_at < before)
    rows = list(
        (
            await reader.session.execute(
                query.order_by(PlaybackState.watched_at.desc()).limit(limit + 1)
            )
        ).all()
    )
    more = len(rows) > limit
    rows = rows[:limit]
    next_at = rows[-1][1].isoformat() if more and rows else None
    ok = {i.node_id for i in await reader.visible([i for i, _ in rows])}
    cards = await reader.cards([i for i, _ in rows if i.node_id in ok])
    return CardPage(items=cards, next=next_at)


async def stats(reader: Any, year: int) -> HistoryStats:
    """Het jaaroverzicht. Telt de laatste keer dat je iets zag (playback_state.watched_at): een
    film die je twee keer zag, telt één keer, in het jaar van de laatste keer."""
    user, profile = _who(reader)
    session = reader.session
    start = dt.datetime(year, 1, 1, tzinfo=dt.UTC)
    end = dt.datetime(year + 1, 1, 1, tzinfo=dt.UTC)
    rows = list(
        (
            await session.execute(
                select(MediaItem, PlaybackState.watched_at, PlaybackState.duration_ms)
                .join(PlaybackState, PlaybackState.node_id == MediaItem.node_id)
                .where(
                    PlaybackState.user_id == user,
                    PlaybackState.profile == profile,
                    PlaybackState.watched.is_(True),
                    PlaybackState.watched_at >= start,
                    PlaybackState.watched_at < end,
                    MediaItem.kind.in_(("movie", "episode", "video")),
                )
            )
        ).all()
    )
    visible = {i.node_id for i in await reader.visible([i for i, _, _ in rows])}
    rows = [r for r in rows if r[0].node_id in visible]
    out = HistoryStats(year=year)
    ms = 0
    months: Counter[int] = Counter()
    shows: Counter[uuid.UUID] = Counter()
    keys: Counter[Key] = Counter()
    # Gezien gemarkeerd (zonder te kijken) heeft geen duur in playback_state: dan die van de probe
    probed = await _durations(session, [i.node_id for i, _, d in rows if not d])
    for item, at, duration in rows:
        ms += max(int(duration or probed.get(item.node_id, 0)), 0)
        months[(at if at.tzinfo else at.replace(tzinfo=dt.UTC)).month] += 1
        if item.kind == "movie":
            out.movies += 1
            if (k := item_key(item)) is not None:
                keys[k] += 1
        elif item.kind == "episode":
            out.episodes += 1
            if item.show_id is not None:
                shows[item.show_id] += 1
        else:
            out.videos += 1
    out.hours = round(ms / 3_600_000 * 2) / 2
    out.busiest_month = months.most_common(1)[0][0] if months else None
    show_rows = {}
    if shows:
        found = await session.scalars(select(MediaShow).where(MediaShow.id.in_(list(shows))))
        show_rows = {s.id: s for s in found}
    for sid, n in shows.most_common():
        if sid in show_rows:
            if (k := show_key(show_rows[sid])) is not None:
                keys[k] += n
            if len(out.top_shows) < 5:
                out.top_shows.append(GenreCount(name=show_rows[sid].title, count=n))
    genre_count: Counter[str] = Counter()
    for k, f in (await facts_of(session, set(keys))).items():
        for g in set(_genres(f)):
            genre_count[g] += keys[k]
    out.top_genres = [GenreCount(name=g, count=n) for g, n in genre_count.most_common(5)]
    return out


# --- de extra rijen op de start ----------------------------------------------------------------


async def home_more(reader: Any, limit: int = 20) -> HomeMore:
    out = HomeMore(watchlist=await watchlist(reader, limit))
    session = reader.session
    libraries = await _visible_libraries(reader, "movies")
    if not libraries:
        return out
    rows = list(
        await session.scalars(
            select(MediaItem).where(
                MediaItem.library_id.in_(libraries),
                MediaItem.present.is_(True),
                MediaItem.kind == "movie",
                MediaItem.extra.is_(None),
            )
        )
    )
    keyed = {i.node_id: k for i in rows if (k := item_key(i))}
    facts = await facts_of(session, set(keyed.values()))
    # Best beoordeeld (zoals Plex "Top Rated"): wat je nog niet zag, hoogste score eerst
    rated = sorted(
        (i for i in rows if (k := keyed.get(i.node_id)) in facts and facts[k].rating),
        key=lambda i: -(facts[keyed[i.node_id]].rating or 0),
    )
    seen_keys: set[Key] = set()
    unique = []
    for i in rated:
        if keyed[i.node_id] not in seen_keys:
            seen_keys.add(keyed[i.node_id])
            unique.append(i)
    states = await reader.progress([i.node_id for i in unique[:200]])
    fresh = [i for i in unique[:200] if not (states.get(i.node_id) and states[i.node_id].watched)]
    out.top_rated = await reader.cards((await reader.visible(fresh[: limit * 2]))[:limit])
    # Omdat je … keek: de laatste film die je uitkeek, en wat erop lijkt
    user, profile = _who(reader)
    last = (
        await session.execute(
            select(MediaItem)
            .join(PlaybackState, PlaybackState.node_id == MediaItem.node_id)
            .where(
                PlaybackState.user_id == user,
                PlaybackState.profile == profile,
                PlaybackState.watched.is_(True),
                MediaItem.kind == "movie",
                MediaItem.extra.is_(None),
                MediaItem.library_id.in_(libraries),
                MediaItem.present.is_(True),
            )
            .order_by(PlaybackState.watched_at.desc().nulls_last())
            .limit(5)
        )
    ).scalars()
    for item in await reader.visible(list(last)):
        k = item_key(item)
        if k is None or k not in facts:
            continue
        cards = [c for c in await similar_movies(reader, facts[k], item.node_id) if not c.watched]
        if cards:
            out.because_title = item.title
            out.because = cards[:limit]
            break
    return out
