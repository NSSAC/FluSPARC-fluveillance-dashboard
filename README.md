# Fluveillance Dashboard (FluSPARC)

One place to look at the influenza surveillance streams we use for forecasting, side by side,
nationally and for every state. A small pipeline downloads each source, keeps every release it
downloads, builds one harmonized weekly table, and writes a single-file HTML dashboard.

```bash
python pipeline.py status     # what has a new release upstream vs. what we have (no downloads)
python pipeline.py run        # pull what is new -> harmonize -> rebuild the dashboard
python weekly.py              # the regular job: update and publish both dashboards, email on problems
```

Open **`dashboard/index.html`** in a browser. It is self-contained (no network needed); in
JupyterLab, click *Trust HTML*. Pick a state on the hex map, with the search box, or with **Shift + the arrow keys**.
Click a source name to add or remove it, and the smaller chips under it for individual signals. The
selection, seasons, view, and axis mode stay the same as you move between states, and the URL
(`#loc=VA&s=...&r=2023,2025,2026`) can be bookmarked or sent to a colleague.

* **Seasons:** one button per season (MMWR week 30 to week 29, about Aug to Jul), any combination, plus
  quick picks (latest, last 2, last 5, all). Dashed season buttons have no data for the selected
  signals. In the *Timeline* view, skipped seasons are cut out of the time axis and shown as a two-week
  break marked ⫽.
* **Overlay seasons:** the selected seasons are drawn over each other, aligned by MMWR week. The latest
  selected season is the bold line; earlier ones are fainter the older they are and labeled at their peak.
* **Keys:** **← →** step the date (below), **Shift+← → ↑ ↓** move to the next state on the map (right of VA is
  MD) and wrap around at the edges (left of CA is DE, up from US is MS), **/** jumps to the search box. The ◀ ▶ buttons
  go through the states from A to Z. **Reset** (top bar) goes back to the first-visit view: US, default signals, latest season and
  date, unzoomed.
* **The date:** the blue line on the chart is the *set date*, labelled at the top. By default it is the
  latest week with data ("latest · …"). Press **space** with the mouse over the chart to set it to the week
  under the mouse, or step it with **← →**; *back to latest* (or space again) returns to the default. The URL
  keeps a set date (`&d=2025-12-13`).
* **Values panel:** the strip below the chart is the legend and the readout, with one column per source.
  Hovering the chart shows a grey line and, while the date is the default, that week's values. Once a date is
  set, the panel stays on it, so you can scroll it or move the mouse freely. *−* folds it to one line.
* **Forecasts:** with *FluX forecasts* on, the chart shows the forecast **made with data through the set
  date** (reference date = that week + 7 days): median line, 50% band, 95% band, on the NHSN admissions axis.
  By default that is the latest forecast. Step the date with **← →** to replay past forecasts against what
  happened. If the 95% band goes above twice the highest observed value in view, the axis stops there and
  the panel gives the full range ("▲ off chart"). *FluSight forecasts → FluSight ensemble* draws CDC's
  ensemble the same way, with a dotted median and lighter bands.
* **Reviewing the FluX methods (private page):** *FluX forecast preview* has this week's forecast from every method.
  Two or more selected methods are drawn as medians, named at the end of each line; point at a method's button to see
  its 50% and 95% bands. **C** (or *▶ Cycle*) shows the methods one at a time, the selected ones or all if fewer than two
  are selected, with the others in grey and the mean ensemble dotted. The bar above the chart sets the speed
  (0.5-4 s); **[ ]** step by hand, resting the mouse on the chart holds it, **C** or **Esc** stops. State and
  date can be changed meanwhile. Any forecast source with more than three signals gets these controls.
* **Revisions:** NHSN admissions are revised for weeks after they are first published. A light band around
  the NHSN line shows the range of values published for each week across the weekly FluSight releases
  (archived since Sep 2023). With a date set, a **thick line** shows the data *as published then* (the
  release with data through the set week, i.e. what forecasts made then saw), and the latest revised line
  is drawn thin. The panel adds "as published" and "published range" rows.
* **Forecast scores:** with a forecast on, two small charts under the panel score it with the **weighted
  interval score (WIS)** against the latest revised data, with the FluSight ensemble as the dotted baseline
  and labels giving **relative WIS** (model ÷ ensemble, below 1× = better). *This forecast* scores the
  forecast on the chart at horizons h0-h3; at the latest date nothing is observed yet, so step the date back.
  *Season to date* summarizes every forecast of that season whose target week was observed by the set date:
  bar = median WIS, whiskers = middle 50% and 95% (single forecasts as dots when there are fewer than 8),
  with interval coverage underneath. A footnote on the page explains WIS for non-specialists. One very bad
  forecast would flatten these charts, so the axes stop at a multiple of the typical score and anything above
  is pinned to the top (▲, value on hover).
* **Hex map colors** follow the most recently selected signal: either its change in the latest week
  (blue falling, grey within ±10%, red rising) or the latest week as a % of last season's peak. Hover a
  hex for the numbers. Dashed hexes have no data, or a last report more than two weeks older than the
  newest. The selected state has a heavy outline.

The page's season boundary (week 30) differs from the harmonized table's `season` column, which keeps
CDC's week-40 convention.

## Sources

| key | source | what we keep | upstream | updated |
|---|---|---|---|---|
| `flusight` | **FluSight targets** | NHSN flu admissions (count, per 100k); NSSP flu ED % as FluSight scores it | GitHub `cdcepi/FluSight-forecast-hub` `target-data/` | Wed |
| `nhsn_hrd` | **NHSN HRD** (preliminary) | flu admissions since 2020, pediatric admissions, % inpatient beds with flu, % hospitals reporting | data.cdc.gov `mpgq-jmmr` | Wed |
| `nssp` | **NSSP ED visits** | % of ED visits for flu (raw, smoothed); % for any acute respiratory illness (ARI) | data.cdc.gov `rdmq-nq56`; ARI from Delphi V5 | Wed |
| `ilinet` | **ILINet** | % ILI (states unweighted; US also weighted wILI) | Delphi Epidata V5 `fluview_ilinet` | Fri |
| `flusurv` | **FluSurv-NET** | lab-confirmed flu hospitalization rate /100k (all ages; US also 65+, 0-4) | data.cdc.gov `kvib-3txy` (RESP-NET) | Fri |
| `flux` | **FluX forecasts** | UVA FluX ensemble quantile forecasts of NHSN weekly flu admissions **as submitted to CDC**, horizons -1 to +3 weeks | GitHub `cdcepi/FluSight-forecast-hub` `model-output/UVAFluX-Ensemble/` | Wed night |
| `flusight_models` | **FluSight forecasts** | CDC FluSight ensemble quantile forecasts of NHSN weekly flu admissions (horizons 0 to +3), the baseline for forecast scores; optionally the FluSight baseline model | GitHub `cdcepi/FluSight-forecast-hub` `model-output/FluSight-ensemble/` | Wed |
| `flux_preview` | **FluX forecast preview** (internal) | the same forecasts before submission, from every FluX method and ensemble; current season | private GitHub `NSSAC/FluX-forecasting` `output/<model>/format_quant/` (SSH key needed) | Wed afternoon |
| `kinsa` | **Kinsa** (licensed) | % ill for cough/cold/flu (the composite), fever, sore throat, cough, nasal; weekly mean of daily values | Kinsa Insights API | daily |

Caveats you will see in the charts:

* **FluSurv-NET "US"** is the network catchment (about 9% of the population, 13-15 states), not a
  national estimate. Most states have no FluSurv-NET site.
* **NHSN reporting was voluntary May-Oct 2024**, so admissions in that window are near zero. Turn on
  *NHSN HRD → % hospitals reporting* to see coverage. The latest week is preliminary and often
  incomplete (for example, 73% of VA hospitals had reported for 2026-11-07).
* **NSSP ARI** comes from Delphi's mirror and has lagged CDC's flu series by about 4 weeks. CDC's own
  "combined" COVID+flu+RSV column stopped on 2024-09-28, so it is not used.
* **ILINet** comes from Delphi's V5 API. The old `/epidata/fluview/` endpoint (used in
  `CSTE/notebooks/get_ili_data.ipynb`) returns nothing after 2026-09-22.
* **Kinsa** has no data for AK and HI. Weekly values use complete Sun-Sat weeks only, so the current
  partial week is not shown. COUGH_COLD_FLU is Kinsa's composite: it sits above the highest single
  symptom on most days and tracks fever most closely (r = 0.98 nationally). Age cohorts (0-12, 13-100)
  exist only in the history file (to 2026-04-28) because current pulls return the all-age cohort, so
  they are not harmonized.

## Commands

```bash
python pipeline.py status [-s nssp,ilinet]          # remote vs local, per source
python pipeline.py update [-s ...] [--force]         # pull sources whose remote changed
python pipeline.py harmonize                         # rebuild data/harmonized/ from raw snapshots
python pipeline.py dashboard [--public] [--out F]    # rebuild the HTML (--public drops Kinsa)
python pipeline.py run [-s ...] [--public]           # update + harmonize + dashboard
```

Every source also runs on its own, with the same flags:

```bash
python pull/pull_nssp.py --check     # JSON: remote release vs. newest local snapshot
python pull/pull_nssp.py             # pull if new
python pull/pull_nssp.py --force     # pull even if unchanged
python pull/pull_nssp.py --list      # local snapshots
python pull/pull_<source>.py --help  # source-specific options
```

Source-specific options:

* `pull_flusight.py --from-clone PATH` copies `target-data/` from a local git clone instead of
  GitHub. It also downloads `time-series.csv` (every weekly release of the targets since 2023-09, ~100 MB,
  stored gzipped at ~14 MB) for the revision band; since each copy contains all earlier releases, older
  snapshots' copies are deleted (noted in their `_meta.json`). `--no-vintages` skips it. The
  pipeline refuses to store a clone that is *older* than what we already have. On 2026-11-17 the
  team clone at `/project/biocomplexity/aniadiga/forecast/gits/FluSight-forecast-hub` had
  `target-data` from 2026-11-04, while GitHub had 2026-11-12. That is why GitHub is the default.
* `pull_flusight_models.py --models FluSight-ensemble,FluSight-baseline` picks hub models (default: the
  ensemble). It uses the GitHub API (2-3 calls per run, unauthenticated limit 60/hour; set `GITHUB_TOKEN`
  to raise it) and stores only new or changed forecast files.
* `pull_nssp.py --with-counties` also keeps the county/HSA table.
* `pull_kinsa.py --start YYYYMMDD`, `--overlap DAYS` (default 28 days re-requested to catch revisions),
  and `--link-store PATH` (see Kinsa below).

Defaults for these can go in `config.json` (copy `config.example.json`). Command-line flags win.

A source that fails (network, credentials) is reported and skipped. The others still run, and
`harmonize` keeps using that source's last good snapshot. Exit codes are listed in `pipeline.py --help`.

## Data layout

```
data/raw/<source>/<snapshot>/...      every downloaded release, never edited
data/raw/<source>/<snapshot>/_meta.json   URL/dataset, remote version + update time, sha256 per file
data/raw/kinsa/_store/                symlinks to the team's existing Kinsa history
data/harmonized/surveillance_weekly.csv / .parquet
data/harmonized/forecasts.csv / .parquet          quantile forecasts (FluX, FluSight ensemble)
data/harmonized/forecast_scores.csv / .parquet    WIS, absolute error, coverage per forecast and horizon
data/harmonized/vintages.parquet      every published release of NHSN admissions (FluSight time-series)
data/harmonized/signals.csv           signal catalog (label, unit, description)
data/harmonized/manifest.json         which snapshot each source came from, weeks covered
dashboard/index.html                  full dashboard (contains Kinsa: team only)
dashboard/index-public.html           without licensed sources
```

`<snapshot>` is the date the *remote* last changed (e.g. `2026-11-12`), so the same release always
lands in the same folder. A second change on the same day gets `_HHMM`. Old snapshots are kept so
revisions (backfill) can be studied later. Harmonization uses the newest snapshot of each source
(Kinsa: all files, newest wins day by day).

### Forecasts table (`forecasts`)

`data/harmonized/forecasts.csv` / `.parquet`: one row per source × model × reference date × horizon ×
location × quantile (`source, signal, reference_date, target_end_date, horizon, location, abbr, quantile,
value, snapshot`). `source=flux` is the submitted ensemble; `source=flux_preview` has one `signal` per FluX method
(`arima`, `enkf`, `timesfm`, ...), this season only. All earlier seasons are archived in `data/raw/flux_preview/`,
which also holds a small clone of the repository (`_repo`). Pulls store only new or changed files (gzipped).
The FluSight ensemble is `source=flusight_models,
signal=ensemble`.

### Forecast scores (`forecast_scores`)

Built by `harmonize` (`fludash/scores.py`): every forecast at horizons 0-3 whose target week has been
observed, scored against the **latest** NHSN admissions (`flusight.nhsn_flu_admissions`). Columns `source,
signal, reference_date, horizon, target_end_date, location, abbr, observed, median, wis, ae, cov50, cov95,
n_quantiles`. WIS follows the FluSight hub definition: the sum of the quantile (pinball) losses over all
23 quantiles divided by K + ½ (K = 11 intervals), the same as the interval form
[½|y−m| + Σ (α/2)·IS_α] / (K + ½). Relative WIS on the page = the model's summed WIS ÷ the FluSight
ensemble's over the same forecasts.

### Revisions (`vintages`)

`data/harmonized/vintages.parquet`: `source, signal, as_of, date, location, abbr, value`, one row per
release × week × location, from the FluSight hub's `time-series.csv` (target `wk inc flu hosp`). The
dashboard keeps, for each location, the lowest and highest value ever published for each week, and the last
20 weeks of each release (later revisions are small: the 90th percentile change after 16 weeks is ~1%).

### Harmonized table (`surveillance_weekly`)

One row per source × signal × location × week.

| column | meaning |
|---|---|
| `date` | week-ending Saturday (MMWR week) |
| `mmwr_year`, `mmwr_week`, `season` | MMWR year/week; CDC season label, week 40 → 39 (e.g. `2026-27`) |
| `location`, `abbr`, `location_name` | FluSight location code (`US`, `01` … `72`), postal code, name |
| `source`, `signal` | e.g. `nssp`, `flu_ed_pct` (see `signals.csv`) |
| `value`, `unit` | the number and its unit (`Admissions per week`, `% of ED visits`, …) |
| `snapshot` | raw folder the value came from |

```python
import pandas as pd
d = pd.read_parquet("data/harmonized/surveillance_weekly.parquet")
va = d[(d.abbr == "VA") & (d.season == "2026-27")].pivot_table(index="date", columns=["source", "signal"], values="value")
```

## Kinsa (licensed)

Kinsa data is provided under our agreement with Kinsa. Keep `dashboard/index.html` and `data/`
inside the project. Use `python pipeline.py dashboard --public` for anything shared more widely.

* History: link the team's existing store once, instead of re-downloading it:
  `python pull/pull_kinsa.py --link-store /project/bii_nssac/data/kinsa-health`
* Credentials, checked in order: `KINSA_EMAIL` + `KINSA_PASSWORD` environment variables;
  `~/.config/fludash/kinsa.json` with `{"email": "...", "password": "..."}` (`chmod 600` it); an
  interactive prompt. Without credentials in a non-interactive run, Kinsa is skipped and everything
  else still updates.
* The API calls are the same as in `forecast/Kinsa/kinsa_api_pull.py` (login, then one `/signal`
  request for the nation and one per state).
* **Cache.** Every reply is kept in `data/raw/kinsa/_cache/`, shared by `kinsa`, `kinsa_va` and
  `pull/pull_kinsa_regions.py` (DMAs / counties). A pull happens only when Kinsa has published a new
  day (public `latest_date_available`), and then asks each region only for the new day plus the last
  28 days (still revised). Nothing else is requested again, a VA pull after the national one needs no
  request at all, and a pull that fails half way resumes where it stopped.
* **Errors.** A wrong email or password gets HTTP 400 "Incorrect email or password". HTTP 500 is
  Kinsa's side (load or throttling); the pull retries with back-off and keeps what it already got.

## Running it weekly

One command updates both dashboards, publishes both public pages, and emails if something went wrong:

```bash
cd /project/bii_nssac/people/bl4zc/flu-dashboard
python weekly.py                     # add --no-push to look before anything goes public
```

It first does the public sources (pull, rebuild, publish: national, then Virginia), and after that Kinsa, which
is only on the private pages (`dashboard/index.html`, `dashboard/va/index.html`). A slow day at Kinsa
therefore never holds up the public pages. `python weekly.py --help` lists the other options (`--only va`,
`--skip-kinsa`, ...). To do one dashboard by hand, step by step, see
[docs/PUBLISHING.md](docs/PUBLISHING.md).

**When.** Four scheduled jobs (times Eastern). The first three *wait*: they look every 5 minutes and act as soon as
the data is there, so they need no exact release time.

| Starts | Command | Waits for | Then | Gives up |
|---|---|---|---|---|
| Wed 11:00 | `weekly.py hospital` | FluSight targets, NHSN HRD, NSSP | updates and **publishes** as each arrives; Kinsa last | 5 pm |
| Wed 13:00 | `weekly.py preview` | the push to `NSSAC/FluX-forecasting` | rebuilds the **private** page, emails "FluX preview ready"; never publishes | 11:30 pm |
| Thu 06:30 | `weekly.py forecasts` | the FluX forecasts submitted to CDC, the FluSight ensemble | updates and **publishes** as each arrives; Kinsa last | noon |
| Fri 14:00 | `weekly.py` | nothing | everything that is new (ILINet, FluSurv-NET, ...), once | - |

The preview email names the methods that are there and those that were there last week but are missing. The job keeps
looking after the first push; if this week's forecasts are pushed again, it rebuilds and emails what changed.
Other commits to that repository are ignored. The Wednesday and Thursday jobs also pick up anything else that is new.

To run one by hand: `python weekly.py preview --until 18:00`. Sources with nothing new are skipped and an unchanged
page is not republished, so an extra run does no harm. After a holiday, run `weekly.py` again on Monday: ILINet
and others can be late.

| Usual release (Eastern, as seen Nov-Dec 2026) | Sources | Dashboard |
|---|---|---|
| Tue ~4:30 pm | VDH ED and urgent-care visits | Virginia |
| Wed by ~1:15 pm | FluSight targets, NHSN HRD, NSSP | national |
| Wed afternoon, sometimes evening | FluX forecast preview (private page only) | national |
| Wed 8 pm to midnight | FluX forecasts, once submitted to CDC | national |
| Thu by ~8:30 am | FluSight ensemble | national |
| Fri by noon | FluSurv-NET, ILINet | national |
| daily | Kinsa (private pages only) | both |
| irregular | VDH-FluX forecasts | Virginia |

**Alerts.** Copy `alert_emails.example.txt` to `alert_emails.txt` and put one address per line; that file is the
whole mailing list, so add or remove people there (it is not in git, since the repository is public). Check it
with `python weekly.py --test-email`. An email goes out when:

* a source could not be updated (the rest still are, and the page keeps that source's last data);
* a build or publish failed, or the new page would have less on it than the published one (**not published**);
* a source has had nothing new for 12 days (Kinsa: 7). You are told once per source, not every run;
* a waiting job gave up before its data came, or could not reach its source 6 times in a row;
* the run was stopped, or could not start because another one was still going.

The preview job also emails when the preview is ready (to the same list).

`--email always` (or `"weekly": {"email": "always"}` in `config.json`) also sends a short note when all is well.
Each run's full output is in `data/logs/` (the last 60 are kept). `python pipeline.py status` (and
`status --va-only`) shows what is out of date at any time.

**One run at a time.** Everything that writes to the project takes the same lock, on any node. A second
command says who is running and stops; `weekly.py` waits up to 30 minutes first. A killed run leaves no lock
behind, and no half-written tables or pages. Jobs that are only waiting do not hold the lock.

**Kinsa without a prompt.** Save the login once in `~/.config/fludash/kinsa.json`, outside the
repository and readable only by you. This asks for both values, so the password stays out of the shell
history:

```bash
(umask 077; python3 -c 'import getpass,json,pathlib; p=pathlib.Path.home()/".config/fludash/kinsa.json"; p.parent.mkdir(parents=True,exist_ok=True); p.write_text(json.dumps({"email":input("Kinsa email: "),"password":getpass.getpass("Kinsa password: ")})); p.chmod(0o600)')
python pull/pull_kinsa.py            # should update (or say "up to date") without asking
```

**On a schedule.** Not every account may use `crontab` on the cluster; Slurm's `scrontab` does the
same job. Run `scrontab -e` and add (times are Eastern):

```
#SCRON --job-name=fludash-hospital --account=bii_nssac --partition=bii
#SCRON --time=09:00:00 --cpus-per-task=1 --mem=8G --mail-type=FAIL,TIME_LIMIT
#SCRON --output=/project/bii_nssac/people/bl4zc/flu-dashboard/data/slurm-hospital.log --open-mode=append
0 11 * * 3  cd /project/bii_nssac/people/bl4zc/flu-dashboard && /path/to/python-with-pandas weekly.py hospital

#SCRON --job-name=fludash-preview --account=bii_nssac --partition=bii
#SCRON --time=13:00:00 --cpus-per-task=1 --mem=8G --mail-type=FAIL,TIME_LIMIT
#SCRON --output=/project/bii_nssac/people/bl4zc/flu-dashboard/data/slurm-preview.log --open-mode=append
0 13 * * 3  cd /project/bii_nssac/people/bl4zc/flu-dashboard && /path/to/python-with-pandas weekly.py preview

#SCRON --job-name=fludash-forecasts --account=bii_nssac --partition=bii
#SCRON --time=08:00:00 --cpus-per-task=1 --mem=8G --mail-type=FAIL,TIME_LIMIT
#SCRON --output=/project/bii_nssac/people/bl4zc/flu-dashboard/data/slurm-forecasts.log --open-mode=append
30 6 * * 4  cd /project/bii_nssac/people/bl4zc/flu-dashboard && /path/to/python-with-pandas weekly.py forecasts

#SCRON --job-name=fludash-friday --account=bii_nssac --partition=bii
#SCRON --time=04:00:00 --cpus-per-task=1 --mem=8G --mail-type=FAIL,TIME_LIMIT
#SCRON --output=/project/bii_nssac/people/bl4zc/flu-dashboard/data/slurm-friday.log --open-mode=append
0 14 * * 5  cd /project/bii_nssac/people/bl4zc/flu-dashboard && /path/to/python-with-pandas weekly.py
```

The `#SCRON` lines count only for the entry right below them, so each entry has its own.

Give the full path of the Python: a scheduled job starts with a bare environment. The job publishes as
whoever owns the schedule, with their GitHub SSH key (no passphrase prompt is possible) and their Kinsa
file. The jobs stop themselves in time to still send their email (`weekly.py` after 225 minutes, the waiting jobs at most
2 hours after they give up); keep `--time` above that. Slurm's own mail is the backup for a job that dies outright. Only one copy of the project should publish.

Delphi's anonymous limit is 3 snapshot requests per minute, and the ILINet pull waits between
calls. If you have a Delphi API key, export `DELPHI_EPIDATA_KEY`.

## Environment

Python ≥ 3.9 with **pandas** (pyarrow optional; without it the parquet file is skipped). HTTP uses
the standard library, so `requests` is not needed. Plotly.js (basic bundle 2.35.2, MIT) is vendored in
`fludash/vendor/` and inlined into the HTML.

## Publishing

The public dashboard (no Kinsa) is published to GitHub Pages from the cluster with one command:

```bash
PYTHON=/path/to/python-with-pandas ./publish_pages.sh --update   # pull, rebuild, publish
```

(add `--va` for the Virginia page). It builds `dashboard/index-public.html`, refuses to publish licensed data, and pushes it to the
`gh-pages` branch. One-time setup, step-by-step equivalents and troubleshooting:
[docs/PUBLISHING.md](docs/PUBLISHING.md).

## Virginia dashboard

A separate dashboard for Virginia's 35 VDH health districts, 5 health regions and the state. It uses
VDH's ED and urgent-care visits (and both combined), Kinsa for Virginia (private build only) and
UVA's FluX forecasts for Virginia's health regions. Add `--va-only` to any command and only the Virginia sources and
outputs are touched (`data/va/harmonized/`, `dashboard/va/`):

```bash
python pipeline.py run --va-only          # -> dashboard/va/index.html
./publish_pages.sh --va --update          # public VA page -> gh-pages va/index.html
```

Details (sources, the ED+UC method, the hex map, Kinsa sub-state mapping, the password-protected
page): [docs/VIRGINIA.md](docs/VIRGINIA.md).

## Branding

The header logo and the browser-tab icon come from `fludash/assets/`. The page inlines small copies from
`fludash/assets/web/` (so it stays a single file). After replacing a hi-res logo, regenerate them with
`python fludash/assets/make_web_assets.py` (needs Pillow; nothing else in the project does).

## Adding a source

1. Copy the closest `pull/pull_*.py`. Set `key`, `label`, `description`, `signals`, and implement
   `remote()` (cheap "what is the latest release?"), `fetch()` (download into the snapshot
   folder) and `harmonize()` (return `date, location, signal, value, snapshot`).
2. Add the module name to the profile's `modules` in `fludash/geo.py` (`NATIONAL` or `VA`). Its position sets the button order and color.
3. `python pull/pull_new.py && python pipeline.py harmonize && python pipeline.py dashboard`
   (add `--va-only` to both `pipeline.py` commands for a Virginia source).

Easy candidates: CDC/Delphi clinical-lab % positive (`fluview_resp_lab_clinical`), NWSS wastewater
influenza A, and NSSP county/HSA data (already downloadable with `--with-counties`).
