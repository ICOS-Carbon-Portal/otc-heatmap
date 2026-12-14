# CLAUDE.md

Guidance for Claude Code (and human contributors) working in this repository.
For a user-facing overview and quick start, see [README.md](README.md).

## What this is

A single-page **Plotly Dash** dashboard ("OTC KPI Dashboard") for the ICOS Ocean
Thematic Centre. It shows, per ICOS ocean station (`cpmeta:OS`):

- a **heatmap** of the monthly % of fCO₂ records with QC flag `2` (good) among all
  valid Level-2 records;
- a **sub-row per station** with timeline bars: grey = coverage of the latest
  Level-1 NRT data object, hatched amber = station events (maintenance, outages…);
- an **ⓘ icon** next to the station name when the station declares an operational period;
- a collapsible **link table** to station landing pages and latest L2/NRT data objects.

All data comes live from the ICOS Carbon Portal via `icoscp_core` (metadata API,
SPARQL, and data download).

## Commands

```bash
pip install -r requirements.txt          # Python 3.11 (matches Dockerfile)
python app.py                            # dev server on http://localhost:8050
DASH_DEBUG=true python app.py            # hot reload (see "Startup load" below)
gunicorn app:server --bind 0.0.0.0:8050 --workers 2 --timeout 300   # production
docker compose up --build                # container, mounts ~/.icoscp for auth
```

There is **no test suite, linter config or type checker** in the repo. Verify changes
by running the app and checking the figure in a browser (hover texts, bar positions,
`?months=N` URL parameter, the Refresh button).

## Files

| File | Role |
|---|---|
| [app.py](app.py) | Dash app, layout, the two callbacks, all figure building |
| [data_fetch.py](data_fetch.py) | ICOS fetches, KPI computation, in-memory + disk cache; public API is `load_data()` |
| [config.py](config.py) | Constants, `DESCRIPTION` markdown, **all SPARQL queries** |
| [assets/style.css](assets/style.css) | Auto-loaded by Dash |
| `l2_cache.pkl` | Generated at runtime next to `config.py`; git-ignored |

## Data flow

`load_data(force=False)` in [data_fetch.py](data_fetch.py) returns one dict that the
figure callback unpacks. Keys (station ID → value unless stated):

| Key | Source | Notes |
|---|---|---|
| `kpi_pct`, `kpi_nvalid`, `kpi_nqc2`, `kpi_ndays` | L2 data download | DataFrames, index = station ID, columns = `pd.Period` months (continuous range) |
| `station_uri_lookup` | `meta.list_stations` | station ID → landing-page URI |
| `l2_latest`, `l2_urls` | `L2_LATEST_QUERY` | latest L2 end date (`YYYY-MM-DD`) and dobj URL |
| `nrt_start`, `nrt_latest`, `nrt_urls` | `NRT_QUERY` | latest L1 NRT object's start/end dates and URL |
| `operational_period` | `OPERATIONAL_PERIOD_QUERY` | sparse; free text |
| `station_events` | `STATION_EVENTS_QUERY` | sparse; list of `{"description", "start", "end"}`, dates `YYYY-MM-DD`, `end=None` = ongoing |
| `last_refreshed` | — | display string |

When adding a new data source: add the SPARQL query to `config.py`, a `_fetch_*`
function in `data_fetch.py` that maps station URIs to IDs (same pattern as the
existing ones), add the key to `_cache` in `load_data()`, and read it in
`update_heatmap` with `d.get(key, default)` so an older cache shape doesn't crash.

### Caching

- **In-memory:** module-level `_cache`, refreshed when older than `CACHE_TTL`
  (6 h) or when the "Refresh Data" button sets `force=True`. If a fetch fails and a
  cache exists, the stale cache is returned.
- **Disk (`l2_cache.pkl`):** only for the expensive Level-2 KPI. Per station, the
  set of data-object URIs is a fingerprint; a station is re-downloaded only when it
  changes. If you change what `_process_station` computes (e.g. a new column),
  add a check like the existing `"n_days" in ... .columns` guard, or delete the pickle,
  so stale cached frames get recomputed.
- The SPARQL lookups (NRT, L2 latest, periods, events) are cheap and re-run on every refresh.
- Each gunicorn worker holds its own in-memory cache; they share the pickle.

### Startup load

`app.py` calls `load_data()` at import time (so `N_MONTHS_TOTAL` is known for the
input's `max`). With `DASH_DEBUG=true` it only loads in the Werkzeug child process
(`WERKZEUG_RUN_MAIN`) to avoid fetching twice. The first load takes several minutes
without a warm pickle, which is why gunicorn uses `--timeout 300`.

### Authentication

Downloading L2 data (`data.batch_get_columns_as_arrays`) requires ICOS Carbon Portal
credentials configured for `icoscp_core` (stored under `~/.icoscp`). Docker and
docker-compose mount `~/.icoscp` into the container. Metadata/SPARQL calls work
without auth.

## Figure layout (app.py)

The geometry is the easiest thing to break, so read this before editing `update_heatmap`.

- **Two rows per station** on a linear y-axis: a main row (`ROW_MAIN_H = 1.0`) for
  heatmap cells and a sub-row (`ROW_SUB_H = 0.5`) for timeline bars. `main_y` / `sub_y`
  are row centres; `y_edges` gives the heatmap explicit cell edges so the rows can
  differ in height. Sub-rows are blank heatmap cells (`None`) that still carry hover
  text (`sub_row_hover`). The y-range is reversed so the first station is on top.
- **Two overlaid x-axes:** `xaxis` is categorical (month labels) for the heatmap;
  `xaxis2` is a hidden `date` axis covering exactly the visible months, used for
  day-resolution bars. Keep their ranges in sync if you change the window logic.
- **Timeline bars** use `add_timeline_bar`: horizontal `go.Bar` on `xaxis2` with
  `base` = start and `x` = duration in **milliseconds**, clipped to the window.
  Bars are used instead of lines because a bar shows hover along its whole length.
- **`yaxis2`** (right side) shows the NRT date labels at `sub_y`; an invisible
  scatter trace exists only to activate it.
- **Operational period ⓘ** is an annotation with `captureevents=True` and `hovertext`,
  because annotations are the only element in the margin that supports hover.
- Figure height scales with `PX_PER_ROW_UNIT * ROW_PITCH * n_stations`.
- Cell numbers are drawn when ≤ 24 months are shown; otherwise the colourbar is shown instead.
- Free text going into hover labels (event descriptions) must go through `_wrap()`,
  which HTML-escapes and wraps it.

## Conventions

- Stations are identified by their ICOS station **ID** (e.g. `BE-SOOP-Belgica`)
  everywhere in the data dict; URIs are mapped to IDs right after each SPARQL query.
- Dates are passed around as `YYYY-MM-DD` strings; convert with `pd.Timestamp` at use.
- Font is Arial everywhere; set it explicitly on new Plotly text elements.
- User-visible explanatory text lives in `DESCRIPTION` in `config.py` (Markdown,
  HTML allowed). Keep it and README.md in step when behaviour changes.
- Excluded stations: `IGNORE_STATIONS` in `config.py`.
- Dependencies are **pinned** in `requirements.txt` to match production; change a pin
  only on purpose. The Dockerfile pins the base image and distrusts some eMudhra root
  CAs for the certifi fix, so leave that block in place.

## Deployment

- `trunk` is the main branch. **Every push to `trunk` deploys to production on
  Dokku** via [.github/workflows/deploy.yml](.github/workflows/deploy.yml)
  (force push; secrets `DOKKU_REMOTE_URL`, `DOKKU_SSH_PRIVATE_KEY`).
- Work on a feature branch and merge through a pull request.
- Production runs the Dockerfile's gunicorn command.

## Known gotchas

- If the initial `load_data()` at import time fails (ICOS down, no auth, no network),
  the app fails to start: there is no try/except around it at the moment.
- `config.py`'s comment says `DESCRIPTION` is shown below the heatmap; in fact it is
  rendered above it, in a collapsible "Explanatory text" section.
- Stations with no L2 data objects get one placeholder row (current month, `NaN`) so
  they still appear; their hover says "No level 2 data published".
- The "no data" hover distinguishes months after the station's last L2 month
  (computed over the **full** history, not just the visible window) from gaps.
