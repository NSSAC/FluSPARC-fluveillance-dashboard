"""One module per surveillance source. Each defines SOURCE (a fludash.common.Source subclass), or
SOURCES (several sources sharing one download), and runs standalone:
`python pull/pull_<name>.py [--check] [--force] [--list]`.

Which modules belong to which dashboard is set in fludash/geo.py (Profile.modules): the national
dashboard and the Virginia one (--va-only) have separate lists, so updating one never pulls the
other's sources. The order there is the order of the source cards (and colour slots).

To add a source: copy the closest pull_*.py, give it a new `key`, and add the module name to the
profile in fludash/geo.py.
"""
import importlib

from fludash.geo import profile as _profile

MODULES = _profile("national").modules          # kept for older scripts


def sources(profile=None):
    out = []
    for m in _profile(profile).modules:
        mod = importlib.import_module(f"pull.{m}")
        out += [cls() for cls in getattr(mod, "SOURCES", [mod.SOURCE])]
    return out
