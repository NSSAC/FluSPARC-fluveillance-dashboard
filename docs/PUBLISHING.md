# Publishing: git remote and the public dashboard on GitHub Pages

Repository: `git@github.com:NSSAC/FluSPARC-fluveillance-dashboard.git`
Public pages: `https://nssac.github.io/FluSPARC-fluveillance-dashboard/` (national) and
`https://nssac.github.io/FluSPARC-fluveillance-dashboard/va/` (Virginia)

The public pages are built **here on the cluster** and pushed by hand to the repository's `gh-pages`
branch, which GitHub Pages serves. One script does the whole thing: `./publish_pages.sh` for the national
page, `./publish_pages.sh --va` for Virginia. Each run touches only its own page.

## The one rule

**Kinsa data never leaves the cluster.** It is licensed.

* `data/` (raw downloads, harmonized table) and `dashboard/*.html` are in `.gitignore`, so they are never
  committed to `main`.
* Kinsa credentials live in environment variables or `~/.config/fludash/kinsa.json`, never in the repo.
* Only `dashboard/index-public.html` and `dashboard/va/index-public.html` are published. They are built with `--public`, which drops every
  source marked `restricted` (Kinsa).
* `publish_pages.sh` refuses to publish a page that is not a `--public` build or that contains a
  restricted source.

`dashboard/index.html` and `dashboard/va/index.html` (with Kinsa) stay on the cluster for the team.

The public page shows the **FluX forecasts as submitted to CDC**: they are read from the FluSight hub, so a forecast
cannot appear before its submission (usually Wednesday 8-9 pm). The *FluX forecast preview*, with every method before
submission, is marked internal and is never in a public build. It needs an SSH key with read access to
`NSSAC/FluX-forecasting`, and the Virginia forecasts one to `NSSAC/VDH-FluX-forecasting`; without it that pull fails,
is reported, and the last pulled forecasts are used.
The FluSight ensemble (the baseline for the forecast scores) and the NHSN revision history come from the
public FluSight hub; the revision file is a ~100 MB download each Wednesday.

## 1. Before the first push (done once, already done for this repo)

| Item | What to do |
|---|---|
| Visibility | Private or public. GitHub Pages from a **private** repo needs a paid plan for the organization (Team or Enterprise). On Enterprise Cloud the Pages site can also be limited to org members. |
| License | Add a `LICENSE` file (for example MIT or BSD-3) if the repo is public. Third-party notices are in `THIRD_PARTY_NOTICES.md`. |
| Internal paths | `README.md`, `pull/pull_flusight.py` and `pull/pull_kinsa.py` mention cluster paths. That is fine for a private repo; use placeholders for a public one. |
| Check what will be committed | `git status --short` should list only code, docs, `config.example.json`, `alert_emails.example.txt`, `fludash/vendor/` and `fludash/assets/`. Nothing under `data/` or `dashboard/`. |

```bash
cd /project/bii_nssac/people/bl4zc/flu-dashboard
git add -A && git status --short          # review
git commit -m "..."
# note the colon after github.com (a slash gives "repository not found")
git remote add origin git@github.com:NSSAC/FluSPARC-fluveillance-dashboard.git
#   "remote origin already exists"?  fix it instead:  git remote set-url origin git@github.com:NSSAC/FluSPARC-fluveillance-dashboard.git
git push -u origin main
```

## 2. One-time setup for GitHub Pages

### 2a. The first publish (creates the `gh-pages` branch)

The first person to publish creates the branch. Pages can only be pointed at it once it exists.

```bash
cd /project/bii_nssac/people/bl4zc/flu-dashboard
git pull                                  # latest code
PYTHON=/path/to/python-with-pandas ./publish_pages.sh
```

### 2b. Repository settings (needs admin on the repo)

1. **Settings → Pages → Build and deployment → Source: Deploy from a branch.**
2. **Branch: `gh-pages`, folder: `/ (root)` → Save.**
3. After a minute or two, the page is at `https://nssac.github.io/FluSPARC-fluveillance-dashboard/`.
   The Pages settings screen shows the URL and the time of the last deployment.

If the Pages option is missing or greyed out, the NSSAC organization's owners have not allowed Pages
(or the plan does not allow it for private repos). Ask an org owner.

### 2c. Setting up a colleague to publish

Each person who publishes needs:

* **Write access** to the repository (Settings → Collaborators and teams).
* **An SSH key on their GitHub account** that works from the cluster. Test it with
  `ssh -T git@github.com`, which should answer "Hi <username>! You've successfully authenticated".
* **A Python with pandas.** Point `PYTHON` at it (it is `python3` by default).
* **Read access to the harmonized data** (`data/harmonized/`) in the folder they publish from.

They can publish from the shared checkout (`/project/bii_nssac/people/bl4zc/flu-dashboard`, where the
data already is) or from their own clone. In their own clone they need `FLUDASH_DATA` pointing at the shared
data folder, or they have to pull the data themselves (`python pipeline.py run`).

```bash
# own clone, using the shared data
git clone git@github.com:NSSAC/FluSPARC-fluveillance-dashboard.git
cd FluSPARC-fluveillance-dashboard
export FLUDASH_DATA=/project/bii_nssac/people/bl4zc/flu-dashboard/data
PYTHON=/path/to/python-with-pandas ./publish_pages.sh
```

## 3. Publishing each week

After the Wednesday (NHSN, FluSight, NSSP) and Friday (ILINet, FluSurv-NET) releases. Release times and a
the one command that does both dashboards, with email alerts (`python weekly.py`):
[README, Running it weekly](../README.md#running-it-weekly). One dashboard at a time:

```bash
cd /project/bii_nssac/people/bl4zc/flu-dashboard
export PYTHON=/path/to/python-with-pandas

./publish_pages.sh --update        # national: pull new releases, rebuild, publish the public page
./publish_pages.sh --va --update   # Virginia: the same
# or, if the data were already updated today:
./publish_pages.sh
./publish_pages.sh --va
```

Options:

| Command | Does |
|---|---|
| `./publish_pages.sh` | Build `index-public.html` from the current harmonized data, check it, commit to `gh-pages`, push |
| `./publish_pages.sh --update` | First run `pipeline.py run`: pull every source, harmonize, rebuild the team page |
| `./publish_pages.sh --va` | The Virginia page (`va/index.html`) instead; combines with the other options |
| `./publish_pages.sh --no-push` | Everything except the push, so you can look first (see below) |
| `./publish_pages.sh --allow-missing` | Publish even though sources, signals or weeks on the published page are missing from the new one |
| `./publish_pages.sh -m "message"` | Custom commit message (default: `Publish public dashboard, data through YYYY-MM-DD`) |

Look before pushing:

```bash
./publish_pages.sh --no-push
# open .pages/index.html (or .pages/va/index.html) in a browser and check it, then
git -C .pages push origin gh-pages
```

The script stops without publishing if the update crashed, if a public source's data could not be read, or if
the new page has less than the published one (a source, a signal or the latest weeks). When something was
removed on purpose, use `--allow-missing` once.

Republishing the same data does nothing. If only the "built at" time differs from the published page,
the script keeps the published copy and makes no commit.

### What the script does, step by step

Run these commands yourself if the script fails or you want to see each step. Here `.pages/` is a
second checkout of the same repository, on the `gh-pages` branch (a *git worktree*). It is in
`.gitignore`, so it never shows up in `git status` on `main`. For Virginia, add `--va-only` in step 1 and use
`dashboard/va/index-public.html` and `va/index.html` in the others.

```bash
# 1. build the public page from the harmonized data
$PYTHON pipeline.py dashboard --public

# 2. it must be a public build with no licensed source (all three checks print nothing if OK)
grep -q '"public":true' dashboard/index-public.html || echo "STOP: not a --public build"
grep -q '"restricted":true' dashboard/index-public.html && echo "STOP: licensed source inside"
grep -q '"key":"kinsa' dashboard/index-public.html && echo "STOP: Kinsa inside"

# 3. get the gh-pages branch into .pages/
git fetch origin gh-pages
git worktree add -B gh-pages .pages origin/gh-pages      # first time in this checkout
#   (very first publish ever, when origin has no gh-pages yet:  git worktree add --orphan -b gh-pages .pages)
git -C .pages pull --ff-only origin gh-pages             # later times: catch up with other publishers

# 4. copy, commit, push
cp dashboard/index-public.html .pages/index.html
touch .pages/.nojekyll                                   # tells Pages to serve the file as is
git -C .pages add index.html .nojekyll
git -C .pages commit -m "Publish public dashboard, data through 2026-11-14"
git -C .pages push origin gh-pages
```

## 4. Checks after publishing

1. Open the page you published (addresses at the top). Reload without the cache
   (Ctrl+Shift+R or Cmd+Shift+R). Pages can take 1-2 minutes to update after a push.
2. The header should say **public build** and the expected **data through** date.
3. *About the sources* must not list Kinsa or the FluX forecast preview. National: FluSight targets, NHSN HRD, NSSP, ILINet, FluSurv-NET,
   FluX and the FluSight ensemble. Virginia: the VDH visits (influenza, COVID-19, RSV, all respiratory) and FluX Virginia.
4. **Actions** tab: GitHub runs a "pages build and deployment" job for each push to `gh-pages`. A red X
   there means the deployment failed; open it for the reason.

## 5. Troubleshooting

| Problem | Fix |
|---|---|
| `Permission denied (publickey)` | Your SSH key is not on GitHub or not loaded. `ssh -T git@github.com` to test. |
| `remote: Permission to NSSAC/... denied` | You lack write access to the repo. Ask an admin. |
| `gh-pages has diverged from origin` | Someone rewrote `gh-pages`. If the remote copy is right: `git -C .pages fetch origin && git -C .pages reset --hard origin/gh-pages`, then rerun the script. |
| `fatal: '.pages' already exists` or a broken `.pages/` | `git worktree remove --force .pages` (or `rm -rf .pages && git worktree prune`), then rerun. Nothing is lost: the published history is on GitHub. |
| `fatal: a branch named 'gh-pages' is already checked out` | Another worktree in this checkout already has it. `git worktree list` shows where; use that one, or remove it as above. |
| `NOT publishing` ... `missing from the new page` | A source could not be read, or `config.json` is missing (VA forecasts need `va_flux.public`). Fix that, or `--allow-missing` if it was removed on purpose. |
| `another run is in progress` | Wait for it; the message says who and since when. The lock goes away by itself, even if that run is killed. |
| The page did not change | Check the Actions tab for the Pages job, reload without the cache, and check the commit is on GitHub: `git -C .pages log origin/gh-pages -1`. |
| `pipeline.py` errors about pandas | `PYTHON` does not point at a Python with pandas. |

**Undo a bad publish.** This puts the previous version back:

```bash
git -C .pages pull --ff-only origin gh-pages
git -C .pages revert --no-edit HEAD
git -C .pages push origin gh-pages
```

## 6. Notes

* **Size.** Each publish adds one ~2 MB HTML file to the `gh-pages` history; git compresses it to well
  under 1 MB. Two publishes a week is roughly 50-100 MB a year, which is fine for GitHub. If it ever
  matters, the branch can be reset to a single commit with `git push --force`. Coordinate with the other
  publishers before doing that.
* **History.** `gh-pages` keeps every published version, so you can see what the public page showed on
  any date: `git -C .pages log`.
* **Suggested before announcing the page:** a footer line ("Not an official CDC product. Data: CDC
  (NHSN, NSSP, ILINet via Delphi Epidata, FluSurv-NET), FluSight hub.") and a link to the repository.

## Appendix: automating it later with GitHub Actions

Not used now. If the weekly hand publish becomes a chore, a scheduled GitHub Actions workflow can pull the
public sources on GitHub's machines and deploy the page itself. A clean run like this, tested on
2026-11-17, took 1.5 minutes and downloaded 50 MB. Kinsa still never reaches GitHub: the job pulls only
public sources and builds `--public`.

To switch, change **Settings → Pages → Source** to **GitHub Actions**. Add a `DELPHI_EPIDATA_KEY`
repository secret: GitHub's shared runners hit Delphi's anonymous limit of 3 requests per minute.
Then add `.github/workflows/pages.yml`:

```yaml
name: Public dashboard
on:
  schedule:
    - cron: "0 20 * * 3"     # Wed 20:00 UTC
    - cron: "0 20 * * 5"     # Fri 20:00 UTC
  workflow_dispatch: {}
permissions: {contents: read, pages: write, id-token: write}
concurrency: {group: pages, cancel-in-progress: false}
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: {python-version: "3.12", cache: pip}
      - run: pip install -r requirements.txt
      - run: python pipeline.py run -s flusight,nhsn_hrd,nssp,ilinet,flusurv --public --out site/index.html
        env: {DELPHI_EPIDATA_KEY: "${{ secrets.DELPHI_EPIDATA_KEY }}"}
      - run: "! grep -q -e '\"restricted\":true' -e '\"key\":\"kinsa\"' site/index.html"
      - uses: actions/configure-pages@v5
      - uses: actions/upload-pages-artifact@v3
        with: {path: site}
  deploy:
    needs: build
    runs-on: ubuntu-latest
    environment: {name: github-pages, url: "${{ steps.d.outputs.page_url }}"}
    steps:
      - {id: d, uses: actions/deploy-pages@v4}
```

Scheduled workflows are switched off after 60 days without repository activity; any commit or a manual
run turns them back on.
