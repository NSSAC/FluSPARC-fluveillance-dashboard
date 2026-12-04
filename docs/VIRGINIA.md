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

The same Kinsa API and weekly averaging as the national `kinsa` source, but it requests Virginia only,
so a VA update takes seconds instead of the ~13-minute 50-region pull. History back to 2017 comes from
the team's Kinsa store (`data/raw/kinsa/_store`, read only). Statewide only for now: it shows on the
*Virginia* location; districts and regions say "not reported".

### FluX forecasts for Virginia (`va_flux`, private build only for now)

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
* **Public build:** left out (badge *internal*), because the repository is private. To publish them with
  the public VA page: `config.json` `{"va_flux": {"public": true}}`.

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
mark district borders, wider gaps region borders. The separate *VA* hex (top left) is the state.

*Map: Health districts | Health regions* switches the view: in the region view every hex shows its
region's value, region names sit over their regions, and a click selects the region. The line under
the map spells out what is selected (e.g. *Fairfax Health District (FFX) · Northern Health Region*;
for a region, its districts). Shift+← → steps through VA and the districts, or VA and the regions.

To change the layout (finer or coarser grid): `python fludash/assets/va/make_hexgrid.py --cols 26
--preview /tmp/hex.png` (needs scipy, and Pillow for the preview; the county boundaries are downloaded
once into `fludash/assets/va/.cache/`), then rebuild the dashboard.

## Kinsa by district and region (investigation)

**What we have.** Every Kinsa file we hold (the team store since 2017 and our pulls) has only
`region_type` *national* and *state*. The team's API script and ours only ever ask for those two. The
API request takes a `region_type` and `region_id`, but there is no public documentation of other
region types (searched 2026-12-04), and we hold no stored credentials to test with.

**Step 1: find out what the API offers.** With Kinsa credentials:

```bash
python pull/pull_kinsa_va.py --probe
```

This tries `county`, `msa`, `cbsa`, `metro`, `dma`, `zip3`, `zip`, `city`, `hsa`, `hrr`, `region` and
`subregion` for Virginia and prints, for each, whether it returns data, how many regions, and example
region ids. Send the output (or the region ids) and the mapping can be wired in. Asking Kinsa directly
which sub-state geographies the license covers is worth doing in parallel.

**Step 2: map to districts and regions** (depends on what step 1 finds):

| Kinsa geography | mapping | quality |
|---|---|---|
| county / city (FIPS) | `localities.csv` gives each FIPS its district and region exactly; combine as a population-weighted mean of `percent_ill` (or weighted by Kinsa's user counts if the API returns them) | exact; best |
| ZIP3 / ZIP | ZIP → county (HUD or Census ZCTA relationship file), then as above; ZIPs that straddle counties are split by population | good |
| metro area (MSA/CBSA) or media market (DMA) | county → MSA/DMA membership (Census delineation file / Nielsen), each district takes the population-weighted mix of the areas its localities fall in | approximate; rural districts outside any MSA get nothing |

Caveats to settle before showing it to VDH:

* **Sample size.** Small districts (Eastern Shore 45k people, Southside 80k, Lenowisco 82k) may have too
  few thermometer users for a stable weekly signal. Kinsa's `absolute_signal_level` fields hint they
  have confidence measures; we should suppress district-weeks below a minimum count and maybe show
  Kinsa only at region level for small districts.
* **License.** Kinsa stays in the private build only (the public page and `publish_pages.sh` refuse it).
  Check that the Kinsa agreement allows showing it to VDH staff on a password-protected page.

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
