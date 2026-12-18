# Virginia dashboard

A second dashboard, parallel to the national one: the same page and controls, with Virginia's
**35 VDH health districts, 5 health regions and the state** in place of the states. It is fully
separate in use: pulling, harmonizing, building and publishing the Virginia dashboard never pulls a
national source or rewrites a national file, and the reverse.

| | national | Virginia |
|---|---|---|
| commands | `pipeline.py run` | `pipeline.py run --va-only` |
| sources | `flusight`, `nhsn_hrd`, `nssp`, `ilinet`, `flusurv`, `kinsa`, `flux`, `flusight_models` | `va_flu`, `va_covid`, `va_rsv`, `va_resp` (one download), `kinsa_va`, `va_flux` |
| harmonized | `data/harmonized/` | `data/va/harmonized/` |
| pages | `dashboard/index.html`, `index-public.html` | `dashboard/va/index.html`, `index-public.html` |
| publish | `./publish_pages.sh` → `index.html` | `./publish_pages.sh --va` → `va/index.html` |

Raw downloads stay in `data/raw/<source>/` as before; the Virginia sources have their own keys. The
profiles are defined in `fludash/geo.py` (`NATIONAL`, `VA`).

## Commands

```bash
python pipeline.py status --va-only            # what's new for the VA sources
python pipeline.py run --va-only               # pull VA sources, harmonize, build dashboard/va/index.html
python pipeline.py dashboard --va-only --public    # dashboard/va/index-public.html (no Kinsa)
./publish_pages.sh --va [--update]             # publish the public VA page as va/index.html on gh-pages
```

`python weekly.py` does this and the national dashboard together ([README](../README.md#running-it-weekly)).
`--profile va` is the same as `--va-only`. Every command takes it.

## Sources

### VDH ED and urgent care visits (`va_flu`, `va_covid`, `va_rsv`, `va_resp`)

[Detailed Respiratory Emergency Department Visits Public Use Dataset](https://data.virginia.gov/dataset/detailed-emergency-department-visits-public-use-dataset)
on data.virginia.gov (NSSP-based, published by VDH every Tuesday; weekly from 2020-01-04). One CSV
with, for each week, health district or region and facility type (*Emergency Department* or *Urgent
Care*): % of visits and counts diagnosed with influenza, COVID-19, RSV and any of the three. Geography
is the patient's district; *Out of State* patients are left out. A row whose district equals its
region is VDH's region total.

One download becomes one card per disease: **Influenza**, **COVID-19**, **RSV** and **COVID+flu+RSV**
(VDH's "combined"). Each card has % of visits and visits per week for:

* **ED+UC** (`all_pct`, `all_visits`): emergency department and urgent care together, computed. The
  file has no visit totals, but each (count, percent) pair gives one, total = count / percent × 100.
  The pair with the largest percent is used (smallest rounding error; the four pairs agree within
  about 0.7%). Weeks where every pair is zero or suppressed borrow the total from neighbouring weeks;
  a suppressed count ("*", small numbers) is filled in as percent × total / 100. Then
  ED+UC % = (ED count + UC count) / (ED total + UC total) × 100.
* **ED** (`ed_pct`, `ed_visits`) and **UC** (`uc_pct`, `uc_visits`): VDH's percentages as published.
* **Virginia** (the statewide location) is the same sums over the five regions.

Check: the statewide ED flu % computed this way matches CDC's NSSP Virginia series on the national
dashboard (correlation 0.999, median ratio 0.99, 2022-2026). Urgent care runs higher than ED for flu
(7.1% vs 4.8% statewide in the week ending 2026-11-28).

The portal serves the file through a pre-signed S3 redirect that Python's automatic redirect breaks
(it keeps `:443` in the host and S3 rejects the signature); `pull_va_resp.py` follows it by hand.

### Kinsa, Virginia (`kinsa_va`, licensed)

The same Kinsa API, cache and weekly averaging (mean of complete Sun–Sat weeks) as the national `kinsa`
source, for Virginia only. Private build only.

* **Virginia:** Kinsa's statewide series, all five symptom signals, history back to 2017 from the team's
  Kinsa store (`data/raw/kinsa/_store`, read only).
* **Health districts and regions:** Kinsa's **county** values (`region_type` "county", all 133 Virginia
  counties and cities, FIPS 51xxx, matched 1:1 to `localities.csv`), cough/cold/flu by default. Each
  county's weekly mean, then the **population-weighted mean** (2024 populations) of the counties in each
  district and region. History starts 365 days before Kinsa's latest day on the first pull (2025-12
  today); `python pull/pull_kinsa_va.py --force --county-start 20250701` reaches back further (one request
  per 31 days, cached). More symptoms: `config.json` `{"kinsa_va": {"county_signals": ["COUGH_COLD_FLU", "FEVER"]}}`.
* Checks (2025-12 to 2026-11): the population-weighted county mean follows Kinsa's statewide series
  (correlation 0.97), about 5% lower, which is why the VA location keeps the statewide series. District and
  region series follow VDH's flu ED+UC % (correlation 0.76–0.95, median 0.90; lowest Eastern Shore).
* Kinsa gives 17 small localities (mostly independent cities; 3.5% of Virginians) their media market's
  (DMA) value rather than their own. Districts most affected (share of population with its own series):
  Pittsylvania-Danville 59%, Crater 62%, Central Shenandoah 79%, Alleghany 83%; all others 90% or more.
* A daily update costs one county request (all US counties, ≤ 31 days) and no state request when the
  national pull ran first.

### FluX forecasts for Virginia (`va_flux`)

UVA's FluX forecasts for VDH, from the private repository
[NSSAC/VDH-FluX-forecasting](https://github.com/NSSAC/VDH-FluX-forecasting) (`output/<model>/format_quant/`,
FluSight hub quantile format). Two signals: **FluX mean ensemble** (the default on a first visit, with
*Flu ED+UC visits*) and **FluX median ensemble**. They forecast **ED + urgent care visits diagnosed with
influenza per week** (`va_flu.all_visits`) for the five **health regions and Virginia**, not districts. The
dashboard draws them on that series, at the week before the reference date through 3 weeks after, and
scores them against it (WIS; no baseline model, so no relative WIS). The pull works like the national FluX
one (blobless clone in `data/raw/va_flux/_repo`, only new or changed files stored).

* The files' `target` column says "wk inc flu hosp", but the values are ED+UC flu visits.
* **The forecasts are on a doubled scale.** The forecasters' truth series sums every row of VDH's file within
  a region: the district rows *and* VDH's region-total row, so every visit is counted twice. Checked on
  all 15 reference dates (2025-11-15 to 2026-02-21): the nowcasts (h = −1 medians) are 0.99× that doubled
  series and 1.97× the real ED+UC counts, in every region; the median ensemble is at 1.93–2.00× on every
  date. `pull_va_flux.py` therefore checks each reference date (median over models and locations of
  nowcast / observed ED+UC visits) and divides by 2 when the ratio is nearer 2 than 1. Once the
  forecasters fix their truth data, new dates come out near 1 and are left alone. To force a factor:
  `config.json` `{"va_flux": {"scale": 0.5}}` (1 = as published).
* Older files in the same folders are US state forecasts (to 2025-05); those rows are dropped.
* **Public build:** the forecasts are public (they are published, even though the repository is private),
  set by `config.json` `{"va_flux": {"public": true}}`. Without that setting they would be left out of the
  public page (badge *internal*).

## Geography

* `fludash/geo.py`: district and region codes and names (as VDH's ED dataset spells them, plus aliases
  for older names such as Thomas Jefferson → Blue Ridge).
* `fludash/assets/va/localities.csv`: all 133 Virginia localities (95 counties, 38 cities): FIPS,
  locality, health district, health region, 2024 population (Census PEP). District membership is from
  VDH's *VDH-COVID-19-PublicUseDataset-Cases* (FIPS, locality, VDH health district); region from the
  ED dataset. All 133 FIPS and all 35 districts match across the three sources.
* `fludash/assets/va/hexgrid.json`: the hex map, built by `fludash/assets/va/make_hexgrid.py`.

**Hex map.** A grid of about 150 small hexes laid over the state (Census generalized 1:500k county
boundaries, land only), so the map keeps Virginia's shape. Each hex belongs to the district with the
most land in it, so districts get space roughly in proportion to their area. The small city districts
(Alexandria, Arlington, Norfolk, Portsmouth, Richmond, ...) would win no hex on area alone; each
district first gets one "seed" hex where it has the most land (chosen for all districts together), so
every district has at least one. The district code is written on its most central hex; white gaps
mark district borders, wider gaps region borders. The separate patch of seven hexes
(*Virginia*, top left) is the state.

*Map: Health districts | Health regions* switches the view: in the region view every hex shows its
region's value, region names sit over their regions, and a click selects the region. The line under
the map spells out what is selected (e.g. *Fairfax Health District (FFX) · Northern Health Region*;
for a region, its districts). Shift + the arrow keys move on the map, to the next
district or region in that direction, and wrap around at the edges; the ◀ ▶ buttons go through them in a list.

To change the layout (finer or coarser grid): `python fludash/assets/va/make_hexgrid.py --cols 26
--preview /tmp/hex.png` (needs scipy, and Pillow for the preview; the county boundaries are downloaded
once into `fludash/assets/va/.cache/`), then rebuild the dashboard.

## Kinsa DMAs and counties

Kinsa serves `region_type` **`county`** (requests up to 31 days) and **`dma`** (Nielsen media markets;
requests up to a year). The dashboard uses counties (above), because they map exactly onto districts and
regions. DMAs cross district lines and their county membership is Nielsen's, so they are not on the
dashboard; pull them for analysis with:

```bash
python pull/pull_kinsa_regions.py                          # VA DMAs, last 365 days, cough/cold/flu
python pull/pull_kinsa_regions.py --region-type county     # VA counties and cities
python pull/pull_kinsa_regions.py --signals COUGH_COLD_FLU,FEVER --start 20250101
```

Output in `data/raw/kinsa_regions/`. The 12 DMAs with Virginia localities: Washington DC, Richmond-Petersburg,
Norfolk-Portsmouth-Newport News, Roanoke-Lynchburg, Charlottesville, Harrisonburg, Tri-Cities TN-VA,
Bluefield-Beckley-Oak Hill, Salisbury, Greensboro-High Point-Winston Salem, Raleigh-Durham,
Charleston-Huntington (Kinsa ids 511–584). Before showing Kinsa to VDH, check that the Kinsa agreement
allows it on a password-protected page.

## Private (password-protected) page

GitHub Pages cannot password-protect a page, so the private VA page (`dashboard/va/index.html`, with
Kinsa) must be served from a machine we control. The page is one self-contained HTML file (Plotly and
the data inlined, no other requests), so any static web server works. Planned setup with nginx and
HTTP basic auth:

```bash
# on the web server, once
sudo htpasswd -c /etc/nginx/fluveillance.htpasswd alice      # -c only for the first user
sudo htpasswd /etc/nginx/fluveillance.htpasswd bob

# each week, from the cluster
python pipeline.py run --va-only
rsync -av dashboard/va/index.html web-server:/srv/fluveillance/va-private/index.html
```

```nginx
server {
    listen 443 ssl;                                   # basic auth sends the password: HTTPS only
    server_name fluveillance.example.org;
    ssl_certificate     /etc/letsencrypt/live/fluveillance.example.org/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/fluveillance.example.org/privkey.pem;

    root /srv/fluveillance;

    location /va-private/ {
        auth_basic           "Fluveillance (VDH partners)";
        auth_basic_user_file /etc/nginx/fluveillance.htpasswd;
        add_header Cache-Control "no-store";
        add_header X-Robots-Tag "noindex, nofollow";
        try_files $uri $uri/index.html =404;
    }
}
```

Keep `data/` and `dashboard/` out of git (they are in `.gitignore`, including `dashboard/va/`).
