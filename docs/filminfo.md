# Movie and series info (plugin `filminfo`)

Request from Jonas (6-12): more professional movie and series info: poster, description, actors
(free API with a monthly quota or an own AI container). Poster, summary, genres and age rating
already came from TMDB when matching; this plugin adds the rest, also from TMDB (free, the key
Media already uses). An own AI container is not needed.

## What you see

On the page of a matched movie and of a series, below the header, a block **About this
movie/series**:

- tagline, a **Watch trailer** button (YouTube, new tab) and a link to IMDb;
- director, writers (movie) or created by and network (series), genres, date, runtime, seasons
  and episodes, studio, country, original language, status, budget and revenue, score with votes;
- **Cast**: up to 20, with role; the first 12 with a photo.

## How it works

1. The page requests `GET /api/v1/filminfo/items/{node}` (movie) or `/shows/{id}` (series).
2. The app uses the TMDB id of the match. Not matched, library not looked up online, no working
   TMDB key or TMDB unreachable: `null`, and the page shows nothing.
3. One request to TMDB (`/movie/{id}` or `/tv/{id}` with `credits`/`aggregate_credits`, `videos`,
   `external_ids`), read defensively in `tmdb.extras_of`.
4. Actor photos go through `http.py` and `art.store` (re-encoded as WebP) to the temporary folder
   `art-tmp` (24 hours), with a signed address valid for 12 hours. The browser never talks to
   TMDB directly.
5. The answer stays in the API's memory for 6 hours (at most 500 movies/series).

No migration, no job. Off: no routes, no block, no traffic to TMDB.

## Code

| Where | What |
|-------|------|
| `api/app/media/providers/tmdb.py` | `extras_of`, `Tmdb.extras` |
| `api/app/filminfo.py` | permissions, cache, photos |
| `api/app/routers/filminfo.py` | the two routes |
| `web/src/filminfo/FilmInfo.tsx` | the block (own chunk, dictionary `filminfo`) |
