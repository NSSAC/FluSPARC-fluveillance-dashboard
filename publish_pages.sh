#!/usr/bin/env bash
# Publish the PUBLIC dashboard (no licensed sources such as Kinsa) to GitHub Pages.
#
# The page is built here on the cluster and committed to the `gh-pages` branch, which GitHub Pages
# serves. That branch is checked out in a separate folder, .pages/ (a git worktree), so your
# working copy of `main` is never touched.
#
# usage:  ./publish_pages.sh              build index-public.html from the current harmonized data, publish
#         ./publish_pages.sh --update     pull new releases first (pipeline.py run), then publish
#         ./publish_pages.sh --no-push    do everything except `git push` (to look first)
#         ./publish_pages.sh -m "msg"     custom commit message
#         ./publish_pages.sh --va         the Virginia dashboard instead: builds dashboard/va/index-public.html
#                                         and publishes it as va/index.html (the national page is not touched)
#
# environment: PYTHON (a python with pandas; default python3), PAGES_REMOTE (default origin)
# See docs/PUBLISHING.md.
set -euo pipefail
cd "$(dirname "$0")"

PY=${PYTHON:-python3}
REMOTE=${PAGES_REMOTE:-origin}
BRANCH=gh-pages
WT=.pages
UPDATE=0; PUSH=1; MSG=""; VA=0

while [ $# -gt 0 ]; do
  case "$1" in
    --update) UPDATE=1 ;;
    --no-push) PUSH=0 ;;
    -m) MSG="$2"; shift ;;
    --va|--va-only) VA=1 ;;
    -h|--help) sed -n '2,17p' "$0"; exit 0 ;;
    *) echo "unknown option: $1 (see --help)" >&2; exit 2 ;;
  esac
  shift
done
die() { echo "publish: $*" >&2; exit 1; }
if [ "$VA" = 1 ]; then
  PROFILE=(--va-only); HTML=dashboard/va/index-public.html; DEST=va/index.html; WHAT="Virginia dashboard"
else
  PROFILE=(); HTML=dashboard/index-public.html; DEST=index.html; WHAT="public dashboard"
fi

# ---- 1. build the public page -----------------------------------------------------------------
if [ "$UPDATE" = 1 ]; then
  # pulls every source (Kinsa too, for the team page), harmonizes, rebuilds dashboard/index.html;
  # a source that fails is skipped and reported, so carry on
  "$PY" pipeline.py run "${PROFILE[@]}" || echo "publish: some sources failed to update (see above); publishing the rest"
fi
"$PY" pipeline.py dashboard --public "${PROFILE[@]}"

# ---- 2. refuse to publish licensed data -------------------------------------------------------
[ -s "$HTML" ] || die "$HTML was not built"
grep -q '"public":true' "$HTML" || die "$HTML is not a --public build"
if grep -q '"restricted":true' "$HTML" || grep -q '"key":"kinsa' "$HTML"; then
  die "$HTML contains a licensed source; NOT publishing"
fi
THROUGH=$(grep -o '"data_through":"[0-9-]*"' "$HTML" | head -1 | cut -d'"' -f4)
[ -n "$MSG" ] || MSG="Publish $WHAT, data through ${THROUGH:-unknown}"

# ---- 3. check out gh-pages in .pages/ (created on first use) ----------------------------------
git worktree prune
git fetch --quiet "$REMOTE" "$BRANCH" 2>/dev/null && HAVE_REMOTE=1 || HAVE_REMOTE=0
if [ ! -e "$WT/.git" ]; then
  rm -rf "$WT"
  if [ "$HAVE_REMOTE" = 1 ]; then
    git worktree add -B "$BRANCH" "$WT" "$REMOTE/$BRANCH"        # someone has published before
  else
    git worktree add --orphan -b "$BRANCH" "$WT"                 # first publish ever (git >= 2.42)
  fi
elif [ "$HAVE_REMOTE" = 1 ]; then
  git -C "$WT" pull --quiet --ff-only "$REMOTE" "$BRANCH" || die "gh-pages has diverged from $REMOTE; see docs/PUBLISHING.md"
fi

# ---- 4. commit and push -----------------------------------------------------------------------
strip_stamp() { sed 's/"generated":"[^"]*"//; s/built [0-9-]* [0-9:]*//' "$1"; }   # ignore the build time
if [ -f "$WT/$DEST" ] && cmp -s <(strip_stamp "$HTML") <(strip_stamp "$WT/$DEST"); then
  echo "publish: same data as the published page (only the build time differs); keeping the published copy"
else
  mkdir -p "$(dirname "$WT/$DEST")"
  cp "$HTML" "$WT/$DEST"
fi
touch "$WT/.nojekyll"                                            # serve the file as is
git -C "$WT" add "$DEST" .nojekyll
if git -C "$WT" diff --cached --quiet; then
  echo "publish: the page is unchanged since the last publish; nothing to commit"
else
  git -C "$WT" commit --quiet -m "$MSG"
  echo "publish: committed \"$MSG\" on $BRANCH"
fi
if [ "$PUSH" = 1 ]; then
  git -C "$WT" push "$REMOTE" "$BRANCH"
  echo "publish: pushed. GitHub Pages usually updates within a minute or two."
else
  echo "publish: not pushed (--no-push). Inspect $WT/, then: git -C $WT push $REMOTE $BRANCH"
fi
