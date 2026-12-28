# fitness-tracker

A personal training log that runs without a server of its own. Activities come in from three kinds of source, are merged into one store in a private Supabase (Postgres) database, and are shown on a dashboard (a map of every route plus progress charts) that only you can open. A small public `summary.json` is published for the portfolio and other sites.

**This repo is public and holds code only.** No activity data is committed: the activities live in Supabase, and `data/`, `imports/` and the generated files are gitignored.

```
Strava export zip / GPX·TCX·FIT ─┐  scripts/import_files.py  (manual, free, run locally)
Google Health API (Fitbit/Pixel) ─┼▶ scripts/sync_google.py   (hourly, free)          ─▶ Supabase: activities ─▶ scripts/build.py ─┬▶ dashboard      (owner-only)  → GitHub Pages site, after sign-in
Strava API                       ─┘  scripts/sync_strava.py   (hourly, optional: needs                                               └▶ public_summary (anyone)     → summary.json for the portfolio
                                                               a Strava subscription)
```

- **Supabase `activities`** is the source of truth: one row per activity, with the full record as JSON. The same workout arriving from two sources (a watch run that also synced to Strava) is merged into one record: same sport, start within 3 minutes. Strava's numbers take precedence, and the other source only fills gaps.
- **Access rules** (in `supabase/schema.sql`): only the secret key (held by the GitHub Action and your local `.env`) can write. Only the owner's signed-in account can read `activities` and `dashboard`. Anyone can read `public_summary`.
- **`site/`** is the static dashboard, deployed to GitHub Pages. Visitors get a sign-in screen; you sign in with an emailed link, and it then loads your data straight from Supabase. It shows a route map colored by sport, weekly training time, run pace, running efficiency (metres per heartbeat), ride power, swim pace, best efforts and an activity table, with filters for sport and date range. `site/config.js` holds the project URL and *publishable* key, which are public by design.
- **`summary.json`** holds totals (this year and all time), best efforts, the last 12 weeks of distance and the 5 most recent activities. It contains no routes and no heart rate.
- **`scripts/update.py`** runs every source and then rebuilds. The hourly GitHub Action runs it, and sources that aren't configured are skipped.
- **`scripts/ask.py`** is optional AI analysis with Claude. Nothing else depends on it.

## Setup

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # fitdecode, for .fit files
cp .env.example .env
```

### Supabase (the database)

This is already set up for this repo (project `fitness-tracker`, owner `qklemoine@gmail.com`). To recreate it:

1. Create a free project at <https://supabase.com>, and put its URL, publishable key, secret key and database password in `.env`.
2. Create a personal access token, then run:
   ```bash
   SUPABASE_ACCESS_TOKEN=sbp_… .venv/bin/python scripts/setup_supabase.py --owner you@example.com --site https://<user>.github.io/fitness-tracker/
   ```
   This creates the tables and access rules, the owner account, and the sign-in settings: emailed links only, new sign-ups off.
3. Update `site/config.js` with the URL and publishable key.

Free Supabase projects pause after about a week with no activity; the hourly Action keeps it active.

### Strava bookmark (free, one click): your latest activities

The quickest way to bring in new Strava activities, with no API, subscription or email:

1. Open `tools/strava-bookmarklet.html` in Chrome and drag the **Strava → tracker** button to your bookmarks bar. Do this once.
2. On strava.com (signed in), click the bookmark. It reads your own training list and GPX routes from Strava's website, as your browser already can, and saves `strava-pull-DATE.json` to Downloads. Your latest 30 activities are included; choose OK when asked to pull everything instead. Nothing is sent anywhere else.
3. Run `python3 scripts/update.py`. It picks up the file from Downloads, updates Supabase and the dashboard, and moves the file to `imports/done/`.

Activities keep their Strava ids, so pulling the same ones again just refreshes them. A later full export merges with them too. The bookmark reads Strava's summary numbers and the GPS file. Heart rate and power come from the GPX when your device recorded them; indoor rides without a GPX keep only the summary.

### Strava export (free, manual): your full history

1. On strava.com, go to **Settings → My Account → Download or Delete Your Account → Request your archive**. Strava emails a link to a zip, usually within a few hours.
2. Import it:
   ```bash
   .venv/bin/python scripts/import_files.py ~/Downloads/export_*.zip
   .venv/bin/python scripts/build.py
   ```
   This reads `activities.csv` (Strava's own distance, moving time, heart rate and power) and each activity's GPX, TCX or FIT file (route, best efforts). Re-importing a newer export later is safe, because activities already stored are refreshed, not duplicated.
3. Single files work too. Drop `.gpx`, `.tcx`, `.fit` or `.gz` files, such as an activity's *Export GPX* from Strava, into `imports/` and run `import_files.py` with no arguments. It imports them and moves them to `imports/done/`. Imports always run on your machine, writing straight to Supabase; `imports/` is gitignored so files never reach the public repo.

The export has no time zones, so local times use `timezone` in `config.json` (default `America/New_York`).

### Google Health API (free, hourly): Fitbit and Pixel Watch workouts

The Google Health API replaced the Fitbit Web API. It includes workouts from Fitbit and Pixel Watch devices and from apps that write to Google Health, and it can export each workout's GPS route as TCX.

1. In [Google Cloud Console](https://console.cloud.google.com/), create a project and enable the **Google Health API**.
2. Under **Google Auth Platform**:
   - Set up the consent screen as *External* and add yourself as a test user.
   - Add the scopes `googlehealth.activity_and_fitness.readonly` and `googlehealth.location.readonly`.
   - Create an OAuth client of type **Desktop app**, and put its ID and secret in `.env` as `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`.
3. Sign in once, then pull your history:
   ```bash
   .venv/bin/python scripts/auth_google.py
   .venv/bin/python scripts/sync_google.py --since 2023-01-01
   ```
4. To make it hourly, push the repo and run `.venv/bin/python scripts/auth_google.py --github`, which stores the three values as repo secrets.

**Sign-in expiry:** while the consent screen is in *Testing*, Google expires the refresh token after 7 days, and the sync then fails with a message telling you to run `auth_google.py` again. Publishing the app (*In production*; for personal use you can skip verification and click through the "unverified app" warning) removes the 7-day limit. Health scopes may be restricted, so if Google doesn't allow publishing, you re-sign in weekly.

Each run downloads routes for up to 40 outdoor workouts that don't have one yet (`GOOGLE_TCX_BUDGET`), so a large backfill finishes over a few runs.

### Strava API (optional, needs a Strava subscription)

Since June 2026, creating a Strava API app requires a Strava subscription. If you have one:

1. Create an app at <https://www.strava.com/settings/api>, with the callback domain `localhost`.
2. Put its ID and secret in `.env`, then run `.venv/bin/python scripts/auth_strava.py --github`.

Without these secrets the Action simply skips Strava.

### GitHub

1. The repo holds code only. Add these repo secrets:
   - `SUPABASE_URL` and `SUPABASE_SECRET_KEY`;
   - the Google secrets (and Strava ones if used).
2. Optional secrets:
   - `GH_PAT` is a fine-grained token with *Secrets: read/write* on this repo. With it, the Action can save a rotated Strava refresh token.
   - `PORTFOLIO_DEPLOY_HOOK` is a Vercel deploy hook URL. When set, the portfolio rebuilds whenever new activities arrive.
3. GitHub Pages: Settings → Pages → Source: *GitHub Actions*. The Action deploys the dashboard and `summary.json` to `https://<user>.github.io/fitness-tracker/`.

The Action runs every hour, on every push to `main`, and from the Actions tab (*Run workflow*). It redeploys Pages only when the data changed or the code was pushed.

## Privacy

- Activities, routes and heart rate are readable only by the owner's signed-in account. The dashboard page itself is public, but without signing in it shows only the sign-in screen.
- `summary.json` is public: totals, best efforts and recent activity names and distances, with no routes.
- Optional privacy zones in `config.json` cut route points near home, work or school out of the dashboard's data, even for you:
  ```json
  { "privacy_zones": [{ "lat": 33.7756, "lng": -84.3963, "radius_m": 400 }] }
  ```

## Goals: compare yourself with an event's field

`goals/` holds benchmark files for events you're training for, and `config.json` → `goals` lists which ones the dashboard shows. Included: IRONMAN 70.3 Augusta (26 Sept 2027), IRONMAN 70.3 Chattanooga (16 May 2027) and the Atlanta Half Marathon (7 March 2027). The Augusta file It has per-leg finish percentiles (fastest 10% and 25%, median, 75th and 90th percentile) from 7,925 finishers in 2021–2025, plus transitions, cut-off, course climbing, and how fast each leg runs relative to an average 70.3.

The dashboard's Goals section shows, for each leg:
- where the field finishes, with **your projected time** marked;
- the gap to the median;
- for the bike, the **power the median rider needs** on that course next to your average power;
- a chart of what each of your sessions projects to over time, against the median, top-25% and beginner lines. The bike chart can switch to power.

How projections work:
- **Swim and bike:** your fastest recent pace (median of your 3 best sessions in the last 8 weeks) scaled to the race distance.
- **Run:** Riegel's formula from your best recent run or effort, plus 8% for running off the bike.
- **All legs:** each is multiplied by the course factor.

Set `athlete.weight_kg` in `config.json` for accurate power estimates; 75 kg is assumed until then.

Add another event (optional; runs through Claude Code on your Claude subscription, so no API key or credits, after a one-time `claude auth login`):

```bash
.venv/bin/python scripts/add_goal.py "Publix Atlanta Half Marathon 2027" --activate
```

It writes `goals/<id>.json` with its sources. Check the numbers, or write or edit the file by hand.

## Indoor, pool and treadmill sessions

Activities without GPS still count everywhere. They're in the totals, weekly time and table, and in each sport's chart as hollow dots. On the Runs, Rides and Swims charts, switch to *Distance* or *Time* for sessions with no pace or speed.

On the map they appear as numbered circles, one per sport, and clicking a circle lists its sessions. By default the circles sit in the middle of your routes. To pin them somewhere meaningful, set `no_gps_locations` in `config.json`:

```json
{ "no_gps_locations": { "Swim": { "lat": 33.7756, "lng": -84.4031, "label": "Pool" },
                        "Ride": { "lat": 33.78, "lng": -84.39, "label": "Indoor trainer" } } }
```

## Local use

```bash
.venv/bin/python scripts/update.py                   # import + sync every configured source, rebuild
python3 -m http.server -d site 8734                  # dashboard at http://localhost:8734 (sign-in works there too)
sqlite3 data/activities.db "select sport, count(*), round(sum(distance_m)/1000) from activities group by 1"

# Try the dashboard with fake data before connecting Strava:
python3 scripts/sample.py && ACTIVITIES_FILE=data/sample.jsonl python3 scripts/build.py && cp site/data.json site/sample-data.json && python3 scripts/build.py
# then open http://localhost:8734/?data=sample-data.json  (local file, no sign-in)
```

## AI tools (optional)

`ask.py` and `add_goal.py` run through the Claude Code CLI (`claude -p`), so they use your Claude Pro/Max subscription rather than paid API credits. They strip `ANTHROPIC_API_KEY` from the environment so they can't bill the API by accident. They run on your Mac only; the hourly GitHub Action never uses AI.

```bash
claude auth login   # once, signed in with your Claude account
python3 scripts/ask.py "How has my aerobic fitness changed since September?"
python3 scripts/ask.py --days 30 "Write a short recap of this month"
```

It sends Claude a compact table of activities from the chosen window (no routes). Strava's API terms don't allow sending data obtained *through the Strava API* to AI tools, so if you turn on the Strava API source, leave those activities out of `ask.py`.

## Portfolio ride map

`summary.json` (public, on GitHub Pages) includes `rides`, a ride heatmap in the same shape as the portfolio's `src/content/cycling/rides.json`. Before anything is published:
- 500 m is cut off both ends of every outdoor ride;
- points within 800 m of any spot where two or more rides start or end are dropped;
- points inside the zones in `config.json` `privacy_zones` and the `PUBLIC_PRIVACY_ZONES` secret are dropped (JSON, e.g. `[{"lat": 33.7, "lon": -84.4, "radiusMeters": 800}]`; kept out of the public repo);
- points are thinned to 40 m spacing.

Ride stats in it (distance this year, total, longest, climbing) count every ride, indoor included. The portfolio's `npm run build` pulls this before each deploy. When rides change, the Action calls the `PORTFOLIO_DEPLOY_HOOK` secret (a Vercel deploy hook) after Pages is updated.

## Using the data elsewhere

Public summary, e.g. in the portfolio:

```ts
const stats = await fetch("https://qklemoine.github.io/fitness-tracker/summary.json", { next: { revalidate: 3600 } }).then(r => r.json());
```

It's also readable straight from Supabase: `GET https://<ref>.supabase.co/rest/v1/public_summary?select=data` with the publishable key in an `apikey` header.

For anything richer, query Supabase with the secret key (from your machine or the Action), or run SQL on the local copy `data/activities.db` that `build.py` writes.
