"""Last check before publishing: is the new page at least as complete as the published one?

    python -m fludash.pagecheck NEW.html PUBLISHED.html      exit 0 = fine, 1 = something went missing

Fails if a source or signal on the published page is gone from the new one, or if the new page's data
ends earlier. That is what a source that could not be read, or a missing config.json, looks like.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


def page_data(path) -> dict:
    """The data object inlined in a dashboard page."""
    html = Path(path).read_text()
    return json.JSONDecoder().raw_decode(html, html.index('{"profile":'))[0]


def signals(d: dict) -> dict:
    return {f"{s['key']}.{g['key']}": f"{s['label']}: {g['label']}" for s in d["sources"] for g in s["signals"]}


def problems(new: dict, old: dict) -> list[str]:
    out = []
    a, b = signals(new), signals(old)
    gone = [label for sid, label in b.items() if sid not in a]
    if gone:
        out.append("missing from the new page: " + "; ".join(gone))
    if new["data_through"] < old["data_through"]:
        out.append(f"the new page's data ends {new['data_through']}, the published page's {old['data_through']}")
    return out


def main() -> int:
    new = page_data(sys.argv[1])                  # an unreadable new page is an error
    try:
        old = page_data(sys.argv[2])
    except (ValueError, OSError) as e:
        print(f"pagecheck: cannot read the published page ({e}); not compared", file=sys.stderr)
        return 0
    bad = problems(new, old)
    for p in bad:
        print(f"pagecheck: {p}", file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
