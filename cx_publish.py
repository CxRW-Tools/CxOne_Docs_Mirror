"""Publish: gather the newest deliverables into one folder, with clear dated names.

The working folders (docs/, api/) hold caches, state and every dated build. This step copies
only what a person or agent needs into output/ and keeps that folder tidy:

    output/
      README.md                                   what is here, with the date of each part
      cxone-user-docs-guide-<date>.md             the full user docs (one file)
      cxone-user-docs-reference-<date>.md         compact reference view (start here for agents)
      cxone-user-docs-companion-<date>.jsonl      per-page summaries, search-friendly
      cxone-api-spec-<date>.json                  merged OpenAPI candidate
      cxone-api-spec-report-<date>.md             drift report for the spec
      cxone-mirror-bundle-<date>.zip              the five files above, for download
      supporting/                                 lookup, API/CxQL reference parts, review, index, clusters, changes, drift
      archive/<date>/                             earlier sets, newest 3 kept

User-docs files carry the date of the guide; API-spec files carry the date of the spec. Run it with
`python cx_docs_mirror.py --stage publish` (it also runs at the end of the other stages that write output).
"""

from __future__ import annotations

import os
import re
import shutil
import time
import zipfile

OUT_DIR = "output"
ARCHIVE_KEEP = 3
GUIDE_STEM = "checkmarx-one-docs"
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")

# (source suffix after the guide stem, published name, folder) - folder "" = top level
DOC_PARTS = [
    ("", "cxone-user-docs-guide", ""),
    ("-reference", "cxone-user-docs-reference", ""),
    ("-companion", "cxone-user-docs-companion", ""),
    ("-lookup", "cxone-user-docs-lookup", "supporting"),
    ("-api-reference", "cxone-user-docs-api-pages", "supporting"),
    ("-cxql-reference", "cxone-user-docs-cxql-reference", "supporting"),
    ("-review", "cxone-user-docs-review", "supporting"),
    ("-index", "cxone-user-docs-index", "supporting"),
    ("-clusters", "cxone-user-docs-clusters", "supporting"),
]
EXT = {"": ".md", "-reference": ".md", "-companion": ".jsonl", "-lookup": ".md", "-api-reference": ".md",
       "-cxql-reference": ".md", "-review": ".md", "-index": ".json", "-clusters": ".json"}
BUNDLE_PARTS = ("cxone-user-docs-guide", "cxone-user-docs-reference", "cxone-user-docs-companion",
                "cxone-api-spec", "cxone-api-spec-report")
DESCRIPTIONS = {
    "cxone-user-docs-guide": "All Checkmarx One user docs in one Markdown file. Every page heading has an anchor `#p-<id>`.",
    "cxone-user-docs-reference": "Compact reference view of the docs. Load this first, then open the guide for detail.",
    "cxone-user-docs-companion": "One JSON line per page: summary, aliases, UI path, CLI and API paths. Best for searching.",
    "cxone-api-spec": "Merged OpenAPI 3.0 candidate for the Checkmarx One REST API (live catalog + Stoplight + overlay).",
    "cxone-api-spec-report": "Drift and gap report for the API spec. Read this before relying on the spec.",
}
SPEC_FILE = "cxone_openapi.json"


def _abs(p: str) -> str:
    return os.path.normpath(os.path.abspath(p))


def _safe(base: str, *parts: str) -> str:
    """Join parts onto base, normalise, and refuse any result that is not inside base.
    Every read, copy, move, write and delete in this module takes its path from here."""
    base_abs = _abs(base)
    p_abs = _abs(os.path.join(base_abs, *parts))
    if os.path.commonpath([base_abs, p_abs]) != base_abs:
        raise ValueError(f"refusing to touch {p_abs}: it is outside {base_abs}")
    return p_abs


def _rel(base: str, path: str) -> str:
    return os.path.relpath(_abs(path), _abs(base))


def _names(folder: str) -> list[str]:
    return sorted(os.listdir(_abs(folder))) if os.path.isdir(_abs(folder)) else []


def _newest_dated(folder: str, pattern: str) -> tuple[str | None, str | None]:
    """Newest file (name, date) matching pattern, where the pattern has one DATE placeholder."""
    rx = re.compile(pattern.replace("DATE", r"(\d{4}-\d{2}-\d{2})") + r"$")
    best = None
    for name in _names(folder):
        m = rx.match(name)
        if m and (best is None or m.group(1) > best[1]):
            best = (name, m.group(1))
    return best if best else (None, None)


def _spec_date(api_dir: str) -> str:
    """The spec has no date in its name: take it from the report header, else the file time."""
    if os.path.isfile(_safe(api_dir, "API-SPEC-REPORT.md")):
        with open(_safe(api_dir, "API-SPEC-REPORT.md"), "r", encoding="utf-8", errors="replace") as fh:
            m = DATE_RE.search(fh.readline())
        if m:
            return m.group(0)
    return time.strftime("%Y-%m-%d", time.localtime(os.path.getmtime(_safe(api_dir, SPEC_FILE))))


def _plan(docs_dir: str, api_dir: str) -> tuple[dict[str, tuple[str, str]], str | None, str | None]:
    """published relative path -> (path relative to its working folder, name); plus the two dates.
    Sources are kept as ("docs"|"api", name) pairs so each is re-validated where it is read."""
    plan: dict[str, tuple[str, str]] = {}
    guide, docs_date = _newest_dated(docs_dir, re.escape(GUIDE_STEM) + r"-DATE\.md")
    if guide:
        for suffix, name, folder in DOC_PARTS:
            src = f"{GUIDE_STEM}-{docs_date}{suffix}{EXT[suffix]}"
            if os.path.isfile(_safe(docs_dir, src)):
                plan[f"{folder + '/' if folder else ''}{name}-{docs_date}{EXT[suffix]}"] = ("docs/" + src, name)
        chg, _ = _newest_dated(docs_dir, r"changes-DATE\.md")    # dated by the day the mirror ran
        if chg:
            plan[f"supporting/cxone-user-docs-changes-{docs_date}.md"] = ("docs/" + chg, "cxone-user-docs-changes")
    spec_date = None
    if os.path.isfile(_safe(api_dir, SPEC_FILE)):
        spec_date = _spec_date(api_dir)
        plan[f"cxone-api-spec-{spec_date}.json"] = ("api/" + SPEC_FILE, "cxone-api-spec")
        for src_name, name, folder in (("API-SPEC-REPORT.md", "cxone-api-spec-report", ""),
                                       ("api-spec-drift.json", "cxone-api-spec-drift", "supporting"),
                                       ("api-spec-manifest.json", "cxone-api-spec-manifest", "supporting")):
            if os.path.isfile(_safe(api_dir, src_name)):
                plan[f"{folder + '/' if folder else ''}{name}-{spec_date}{os.path.splitext(src_name)[1]}"] = ("api/" + src_name, name)
    return plan, docs_date, spec_date


def _is_managed(name: str) -> bool:
    return (name.startswith("cxone-") and DATE_RE.search(name) is not None
            and not name.startswith("cxone-mirror-bundle-"))     # the bundle is rebuilt every run


def _archive_stale(out: str, keep: set[str]) -> int:
    """Move dated deliverables that are no longer current into archive/<their date>/."""
    moved = 0
    for sub in ("", "supporting"):
        folder = _safe(out, sub) if sub else out
        for name in _names(folder):
            rel = f"{sub}/{name}" if sub else name
            if os.path.isfile(_safe(folder, name)) and _is_managed(name) and rel not in keep:
                dest_dir = _safe(out, "archive", DATE_RE.search(name).group(0))
                os.makedirs(dest_dir, exist_ok=True)
                if os.path.exists(_safe(dest_dir, name)):
                    os.remove(_safe(dest_dir, name))
                shutil.move(_safe(folder, name), _safe(dest_dir, name))
                moved += 1
    arch = _safe(out, "archive")
    dirs = [d for d in _names(arch) if DATE_RE.fullmatch(d) and os.path.isdir(_safe(arch, d))]
    for d in (dirs[:-ARCHIVE_KEEP] if ARCHIVE_KEEP else dirs):
        shutil.rmtree(_safe(arch, d))
    return moved


def _readme(plan: dict[str, tuple[str, str]], docs_date: str | None, spec_date: str | None, bundle: str | None) -> str:
    L = ["# Checkmarx One docs mirror: latest output", "",
         f"Generated {time.strftime('%Y-%m-%d')}. These are the current files; earlier sets are in `archive/`.", ""]
    L += [f"- User docs as of **{docs_date or 'not built'}**", f"- API spec as of **{spec_date or 'not built'}**", ""]
    L += ["| File | What it is |", "|---|---|"]
    for rel, (_src, name) in sorted(plan.items()):
        if "/" not in rel and name in DESCRIPTIONS:
            L.append(f"| `{rel}` | {DESCRIPTIONS[name]} |")
    if bundle:
        L.append(f"| `{bundle}` | The five files above in one zip. |")
    L += ["", "`supporting/` holds the lookup table, the API-reference and CxQL parts, the review report, the page index,"
          " the clusters, the change report and the spec's drift and manifest files.", "",
          "Each part carries its own date: the user docs and the API spec are refreshed separately, so the two dates can differ.", ""]
    return "\n".join(L)


def publish(docs_dir: str = "docs", api_dir: str = "api", out_dir: str = OUT_DIR) -> dict:
    docs_dir, api_dir, out = _abs(docs_dir), _abs(api_dir), _abs(out_dir)
    base = {"docs": docs_dir, "api": api_dir}
    plan, docs_date, spec_date = _plan(docs_dir, api_dir)
    if not plan:
        print(f"[publish] nothing to publish: no guide in {docs_dir} and no spec in {api_dir}")
        return {"published": 0}
    os.makedirs(_safe(out, "supporting"), exist_ok=True)
    for rel, (src, _name) in plan.items():
        where, fname = src.split("/", 1)
        if (not os.path.isfile(_safe(out, rel))
                or os.path.getsize(_safe(out, rel)) != os.path.getsize(_safe(base[where], fname))
                or os.path.getmtime(_safe(out, rel)) < os.path.getmtime(_safe(base[where], fname))):
            shutil.copy2(_safe(base[where], fname), _safe(out, rel))
    moved = _archive_stale(out, set(plan))

    bundle = None
    parts = [(rel, name) for rel, (_s, name) in plan.items() if "/" not in rel and name in BUNDLE_PARTS]
    if len(parts) == len(BUNDLE_PARTS) and docs_date and spec_date:
        bundle = f"cxone-mirror-bundle-{max(docs_date, spec_date)}.zip"
        for name in _names(out):
            if name.startswith("cxone-mirror-bundle-") and name.endswith(".zip") and name != bundle:
                os.remove(_safe(out, name))
        with zipfile.ZipFile(_safe(out, bundle), "w", zipfile.ZIP_DEFLATED) as z:
            for rel, _name in sorted(parts):
                z.write(_safe(out, rel), rel)
    with open(_safe(out, "README.md"), "w", encoding="utf-8") as fh:
        fh.write(_readme(plan, docs_date, spec_date, bundle))
    print(f"[publish] {out_dir}/: user docs {docs_date or '-'}, API spec {spec_date or '-'}; "
          f"{len(plan)} files, {moved} older moved to archive/" + (f", bundle {bundle}" if bundle else ""))
    return {"published": len(plan), "docs_date": docs_date, "spec_date": spec_date, "bundle": bundle, "archived": moved}


def prune_working(docs_dir: str = "docs") -> list[str]:
    """Delete generated files from older runs in docs/. The newest set stays; the older sets
    live on in output/archive/ if publish had copied them. Does nothing until the newest set has its companion."""
    removed = []
    docs_dir = _abs(docs_dir)
    _g, docs_date = _newest_dated(docs_dir, re.escape(GUIDE_STEM) + r"-DATE\.md")
    if docs_date and os.path.isfile(_safe(docs_dir, f"{GUIDE_STEM}-{docs_date}-companion.jsonl")):
        for name in _names(docs_dir):
            m = DATE_RE.search(name)
            if os.path.isfile(_safe(docs_dir, name)) and m and m.group(0) < docs_date and (
                    name.startswith(GUIDE_STEM + "-") or name.startswith("changes-")
                    or (name.startswith("cxone-mirror-") and name.endswith(".zip"))):
                os.remove(_safe(docs_dir, name))
                removed.append(name)
    return removed
