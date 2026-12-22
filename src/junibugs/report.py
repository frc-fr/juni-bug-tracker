"""The processing report, data/report.json: what each run could not read, and why.

Shared by the five bug trackers, word for word. A document is "read", "left_out"
(read, with parts a known rule leaves out), "suspect" (read, but the result departs
from what the vendor publishes), "unreachable" (the collection could not get it) or
"not_understood" (a layout the code does not read: the code has to be adapted).
Only what is not plainly read is detailed. The site shows the report on etat.html.
"""
import json
import logging
import re
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple, Union

# Below this share of documents read, the update stops and the site keeps its last version.
PUBLISH_MINIMUM = 0.75
# A document that loses more than this share of its bugs is suspect: its last reading is kept.
DROP_LIMIT = 0.5
EXAMPLES = 10
SECTIONS = 50
PROSE = 50
ERRORS = 20
STATUSES = ["not_understood", "unreachable", "suspect", "left_out", "read"]
TO_FIX = ["not_understood", "unreachable", "suspect"]
# What is often a passing incident of the vendor's site turns the run red only when it lasts.
UNREACHABLE_DAYS = 7
SOURCE_HOURS = 48
# log.error(…, extra=ADAPT): the code or its catalog has to be adapted, waiting will not help.
ADAPT = {"adapt": True}
BUCKETS = ("vendor", "read", "ruled", "failed", "unaccounted")
NO_IDS = {"vendor": 0, "read": 0, "ruled": 0, "failed": 0, "unaccounted": []}


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save(path: Path, report: dict) -> None:
    """One document per line, so that a run gives a readable git diff."""
    lines = []
    for name, value in report.items():
        if isinstance(value, list) and value:
            items = ",\n".join("    " + json.dumps(item, ensure_ascii=False, sort_keys=True) for item in value)
            lines.append(f'  {json.dumps(name)}: [\n{items}\n  ]')
        else:
            lines.append(f"  {json.dumps(name)}: {json.dumps(value, ensure_ascii=False, sort_keys=True)}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8")


class _Catcher(logging.Handler):
    def __init__(self):
        super().__init__(logging.ERROR)
        self.messages: List[str] = []
        self.adapt = False

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())
        self.adapt = self.adapt or getattr(record, "adapt", False)


log = logging.getLogger(__name__)


@contextmanager
def source(path: Path, name: str, url: Optional[str] = None) -> Iterator[None]:
    """Run one step of the collection: the errors it logs go to the report, or its success.

    A network failure that stops the step does not stop the run: the other steps go on, and
    what the step had not read yet keeps its last values. Any other exception is a bug: it is raised.
    """
    catcher = _Catcher()
    root = logging.getLogger()
    root.addHandler(catcher)
    try:
        yield
    except (RuntimeError, OSError) as error:  # requests' exceptions are OSErrors.
        log.error("%s: step stopped: %s", name, error)
    except Exception as error:
        catcher.messages.append(f"{type(error).__name__}: {error}")
        catcher.adapt = True
        raise
    finally:
        root.removeHandler(catcher)
        report = load(path)
        sources = {s["name"]: s for s in report.get("sources", [])}
        entry = sources.get(name, {"name": name, "last_success": None, "since": None})
        entry["url"] = url
        if catcher.messages:
            entry["since"] = entry.get("since") if entry.get("status") == "error" else now()
            entry.update(status="error", errors=catcher.messages[:ERRORS], count=len(catcher.messages),
                         adapt=catcher.adapt)
        else:
            entry.update(status="ok", errors=[], count=0, adapt=False, since=None, last_success=now())
        sources[name] = entry
        report["sources"] = sorted(sources.values(), key=lambda s: s["name"])
        save(path, report)


def finding(kind: str, rule: str, page: str, where: str, ids: List[str], detail: str) -> dict:
    return {"kind": kind, "rule": rule, "page": page, "where": where, "count": len(ids), "ids": ids, "detail": detail}


def merged(findings: List[dict]) -> List[dict]:
    """The findings of one document, one per kind, rule, page and place, with a few IDs each."""
    found: Dict[tuple, dict] = {}
    for f in findings:
        key = (f["kind"], f["rule"], f["page"], f["where"])
        if key in found:
            found[key]["ids"] = list(dict.fromkeys(found[key]["ids"] + f["ids"]))
            found[key]["count"] += f["count"]
        else:
            found[key] = {**f, "ids": list(f["ids"])}
    for f in found.values():
        f["ids"] = f["ids"][:EXAMPLES]
    return sorted(found.values(), key=lambda f: (STATUSES.index(f["kind"]), f["rule"], f["page"], f["where"]))


def status_of(findings: List[dict]) -> str:
    return min((f["kind"] for f in findings), key=STATUSES.index, default="read")


def document(key: str, group: str, title: str, url: str, findings: List[dict], ids: Dict[str, Union[list, int]],
             previous: Optional[dict], kept: Optional[str] = None) -> dict:
    """The report entry of one document; `since` is kept while its status stays the same.

    `ids` holds the IDs of each bucket, or their number when they come from a summary.
    """
    status = status_of(findings)
    same = previous and previous.get("status") == status
    return {
        "key": key, "group": group, "title": title, "url": url, "status": status,
        "since": previous["since"] if same else now()[:10], "kept": kept,
        "ids": {**{bucket: size(ids[bucket]) for bucket in BUCKETS if bucket != "unaccounted"},
                "unaccounted": sorted(ids["unaccounted"])[:EXAMPLES]},
        "findings": merged(findings),
    }


def size(bucket: Union[list, int]) -> int:
    return bucket if isinstance(bucket, int) else len(bucket)


def summaries_path(report_path: Path) -> Path:
    """Beside the report: what it says of each document, committed so that the report covers
    every document, those the cache of the run no longer holds included."""
    return report_path.with_name("summaries.json")


def summary(title: str, findings: List[dict], ids: Dict[str, list], headings: Dict[str, bool], prose) -> dict:
    """What the report needs of a document read, before any finding on its download."""
    return {"title": title, "findings": merged(findings), "headings": headings, "prose": sorted(prose),
            "ids": {**{bucket: size(ids[bucket]) for bucket in BUCKETS}, "unaccounted": sorted(ids["unaccounted"])}}


def last_reading(title: str, bugs: int) -> dict:
    """The summary of a document read before the summaries existed: only its bugs are known."""
    return summary(title, [], {**{bucket: [] for bucket in BUCKETS}, "vendor": bugs, "read": bugs}, {}, [])


def save_summaries(path: Path, summaries: Dict[str, dict]) -> None:
    """One document per line, for readable git diffs."""
    lines = ",\n".join(f"{json.dumps(key)}: {json.dumps(summaries[key], ensure_ascii=False, sort_keys=True)}" for key in sorted(summaries))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{{\n{lines}\n}}\n" if lines else "{}\n", encoding="utf-8")


def accounting(listed: set, read: set, findings: List[dict]) -> Dict[str, set]:
    """Each bug ID the vendor lists, in one bucket: read, ruled out, failed, or unaccounted."""
    failed = {i for f in findings if f["kind"] == "not_understood" for i in f["ids"]} - read
    ruled = {i for f in findings if f["kind"] == "left_out" for i in f["ids"]} - read - failed
    vendor = listed | read | ruled | failed
    return {"vendor": vendor, "read": read, "ruled": ruled, "failed": failed, "unaccounted": listed - read - ruled - failed}


def shape(heading: str) -> str:
    """A section title without its releases and numbers: "Open Bugs in Release X"."""
    text = re.sub(r"\S*\d\S*", "X", heading)
    return re.sub(r"(X[\s,/-]*)+X", "X", " ".join(text.split()))


def unused_sections(headings: Dict[str, Dict[str, bool]], urls: Dict[str, str]) -> List[dict]:
    """Section titles the site never reads anything under, by number of documents."""
    seen: Dict[str, dict] = {}
    for key, titles in headings.items():
        for title, used in titles.items():
            if used or not title.strip():
                continue
            entry = seen.setdefault(shape(title), {"heading": shape(title), "documents": set(), "example": urls[key]})
            entry["documents"].add(key)
    ranked = sorted(seen.values(), key=lambda e: (-len(e["documents"]), e["heading"]))[:SECTIONS]
    return [{**e, "documents": len(e["documents"])} for e in ranked]


def publication(documents: List[dict], total: int) -> dict:
    """Whether to publish: enough documents must be read; an unreachable one keeps its last reading.

    So does one a known rule leaves out (withdrawn by the vendor, read from a copy): it fails nothing.
    """
    reachable = total - sum(d["status"] == "unreachable" for d in documents)
    failing = sum(d["status"] == "not_understood" or (d["status"] == "suspect" and bool(d["kept"])) for d in documents)
    share = round(1 - failing / reachable, 3) if reachable else 1.0
    return {"published": share >= PUBLISH_MINIMUM, "read_share": share, "minimum": PUBLISH_MINIMUM}


def build(path: Path, documents: List[dict], total: int, groups: List[dict], sections: List[dict], prose: List[dict]) -> dict:
    """The report of an extraction, with the sources the collection recorded; saved, and returned."""
    report = load(path)
    totals = {status: 0 for status in STATUSES}
    for d in documents:
        totals[d["status"]] += 1
    totals["read"] = total - sum(totals[s] for s in STATUSES if s != "read")
    report.update({
        "generated": now(),
        "publication": publication(documents, total),
        "totals": {"documents": total, **totals},
        "groups": groups,
        "documents": sorted(documents, key=lambda d: (STATUSES.index(d["status"]), d["group"], d["title"])),
        "unused": {"sections": sections, "prose": sorted(prose, key=lambda p: (-p["count"], p["title"]))[:PROSE]},
    })
    report.setdefault("sources", [])
    save(path, report)
    return report


def lasting(since: Optional[str], limit: timedelta) -> bool:
    """Whether something has lasted since then for longer than the limit; an unknown date has."""
    if not since:
        return True
    start = datetime.fromisoformat(since)
    return datetime.now(timezone.utc) - (start if start.tzinfo else start.replace(tzinfo=timezone.utc)) > limit


def remaining(report: dict) -> List[Tuple[bool, str]]:
    """What is left to fix, one line per document or source, and whether it can no longer wait.

    What the code does not read cannot wait. A page or a source that does not answer often comes
    back by itself: it waits UNREACHABLE_DAYS or SOURCE_HOURS, shown on etat.html all along.
    """
    lines = []
    for d in report.get("documents", []):
        if d["status"] not in TO_FIX:
            continue
        rules = ", ".join(sorted({f["rule"] for f in d["findings"]}))
        passing = d["status"] == "unreachable" and not any(f["kind"] in ("not_understood", "suspect") for f in d["findings"])
        urgent = not passing or lasting(d["since"], timedelta(days=UNREACHABLE_DAYS))
        lines.append((urgent, f"{d['status']}: {d['group']} {d['title']} ({rules}) since {d['since']} {d['url']}"))
    for s in report.get("sources", []):
        if s.get("status") == "error":
            urgent = s.get("adapt", False) or lasting(s.get("since"), timedelta(hours=SOURCE_HOURS))
            lines.append((urgent, f"source in error: {s['name']}: {s['errors'][0] if s['errors'] else ''}"))
    return lines


def check(report: dict) -> List[str]:
    """What turns the run red."""
    return [line for urgent, line in remaining(report) if urgent]


def waiting(report: dict) -> List[str]:
    """What may still settle by itself: told, without failing the run."""
    return [line for urgent, line in remaining(report) if not urgent]
