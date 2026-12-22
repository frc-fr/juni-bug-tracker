"""Extract the problem reports of a Junos OS or Junos OS Evolved Release Notes PDF.

The PDFs have a real text layer and bookmarks: one top-level bookmark per product
family ("Junos OS Release Notes for MX Series"), with "Open Issues", "Resolved
Issues", "Known Limitations" and "What's Changed" under it. Each issue is a bullet
ending with its PR number. Anything that does not fit is reported rather than
dropped.

Every PR number of an issue section ends in one bucket of the processing report:
read, left out by a known rule ("ruled"), or not understood ("failed"). A number of
such a section found in none of them is a silent path of the code: the report calls
the PDF suspect. The PR numbers cited elsewhere, as in "What's Changed", are listed
as content the site does not use.
"""
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import fitz

from .normalize import canonical_family, models_in
from .report import accounting, finding

# Some notes glue the number to the word before it ("G.8273.2 maskPR1707127"), or to the one after.
PR = re.compile(r"(?:\bPR\s?|PR)(\d{6,8})(?!\d)")
ENDS_WITH_PR = re.compile(r"(?:\bPR\s?|PR)\d{6,8}\s*[.,;)]*\s*$")
VULNERABILITY = re.compile(r"\bvulnerabilit(?:y|ies)\b", re.I)
CVE_REFERENCE = re.compile(r"[\s(,;]*\bCVE-\d{4}-\d{4,}\b[)]?", re.I)
WORKAROUND = re.compile(r"\b(?:As a )?workaround\s*[:,]\s*", re.I)
RELEASE = re.compile(r"(\d+\.\d+R\d+(?:-S\d+)?)")
TOC_ENTRY = re.compile(r"^(.*?)\s+\|\s+\d+$")
BULLET = "•"
FAMILY_CHAPTER = re.compile(r"Release Notes for (.+)$")
SECTIONS = [
    (r"^open issues", "open"),
    (r"^resolved issues", "resolved"),
    (r"^known limitations", "limitation"),
    (r"^what.s changed", "changed"),
]
UPGRADE_CHAPTER = re.compile(r"upgrade|migration", re.I)
# A section that lists bugs, even under a title the code does not know.
ISSUE_SECTION = re.compile(r"issue|bug|limitation|caveat|problem|fixe", re.I)
# The frame of every Release Notes PDF, not its content: never reported as content left unread.
FRAME = re.compile(
    r"^(table of contents|cover page|introduction|finding more information|requesting technical support|"
    r"documentation feedback)$", re.I)
MAX_SUMMARY = 220
DASH = "—"


@dataclass
class Section:
    family: str
    title: str
    kind: str
    release: Optional[str]
    first_page: int
    last_page: int
    next_title: Optional[str]
    categories: List[str]
    chapter: str = ""


@dataclass
class Item:
    page: int
    category: Optional[str]
    lines: List[str] = field(default_factory=list)
    closed: bool = False


@dataclass
class Document:
    released: Optional[str]
    revised: Optional[str]
    families: List[list]
    models: List[str]
    observations: List[dict]
    changes: List[list]
    notices: List[list]
    # What is not read, and why: a known rule ("left_out"), or a layout to adapt the code to.
    findings: List[dict] = field(default_factory=list)
    pages: Dict[str, Optional[int]] = field(default_factory=dict)
    # PR number: (page, place) where the PDF lists it.
    listed: Dict[str, Tuple[str, str]] = field(default_factory=dict)
    # Each chapter and section title, and whether the site reads something under it.
    headings: Dict[str, bool] = field(default_factory=dict)
    # PR numbers cited outside the issue sections.
    prose: Set[str] = field(default_factory=set)

    @property
    def warnings(self) -> List[str]:
        """What the code cannot read: it has to be adapted."""
        return [f"{f['where'] or 'PDF'}: {f['count']} PRs, {f['detail']}" if f["count"] else f"{f['where'] or 'PDF'}: {f['detail']}"
                for f in self.findings if f["kind"] == "not_understood"]

    @property
    def skipped(self) -> int:
        """The security fixes left out."""
        return sum(f["count"] for f in self.findings if f["rule"] == "security")

    def accounting(self) -> Dict[str, Set[str]]:
        """Each PR number the PDF lists, in one bucket: read, ruled out, failed, or unaccounted."""
        return accounting(set(self.listed), {o["bug_id"] for o in self.observations}, self.findings)


def normalize_title(text: str) -> str:
    return re.sub(r"\W+", "", text.replace("’", "'")).lower()


def section_kind(title: str) -> Optional[str]:
    name = " ".join(title.split()).replace("’", "'").lower()
    return next((kind for pattern, kind in SECTIONS if re.match(pattern, name)), None)


def find_sections(doc: fitz.Document) -> Tuple[List[Section], List[list]]:
    """Return every section of the chapters, and the [family, page] of each family chapter.

    A section outside a chapter of a known family has no family: the code does not read it.
    """
    toc = [(level, " ".join(title.split()), page) for level, title, page in doc.get_toc()]
    sections: List[Section] = []
    families: List[list] = []
    family, chapter = None, ""
    for index, (level, title, page) in enumerate(toc):
        if level == 1:
            match = FAMILY_CHAPTER.search(title)
            family, chapter = (canonical_family(match.group(1)) if match else None), title
            if family and family not in [name for name, _ in families]:
                families.append([family, page])
            continue
        if level != 2:
            continue
        following = next((entry for entry in toc[index + 1:] if entry[0] <= 2), None)
        children = []
        for entry in toc[index + 1:]:
            if entry[0] <= 2:
                break
            if entry[0] == 3:
                children.append(entry[1])
        release = RELEASE.search(title)
        sections.append(Section(
            family=family,
            title=title,
            kind=section_kind(title),
            release=release.group(1) if release else None,
            first_page=page,
            last_page=following[2] if following else len(doc),
            next_title=following[1] if following else None,
            categories=children,
            chapter=chapter,
        ))
    return sections, families


def find_title(lines: List[Tuple[int, str]], title: str, start: int = 0) -> Optional[Tuple[int, int]]:
    """Index of the first and last line holding a title, which may wrap over lines."""
    wanted = normalize_title(title)
    for first in range(start, len(lines)):
        text = normalize_title(lines[first][1])
        if not text or not wanted.startswith(text):
            continue
        last = first
        while len(text) < len(wanted) and last + 1 < len(lines):
            last += 1
            text += normalize_title(lines[last][1])
        if text == wanted:
            return first, last
    return None


def section_lines(doc: fitz.Document, section: Section) -> List[Tuple[int, str]]:
    """Lines of a section, as (page, text), without the page numbers."""
    lines = []
    for number in range(section.first_page, section.last_page + 1):
        for line in doc[number - 1].get_text().splitlines():
            text = " ".join(line.replace("\xa0", " ").split())
            if text and not text.isdigit():
                lines.append((number, text))
    start = find_title(lines, section.title)
    if start:
        lines = lines[start[1] + 1:]
    if section.next_title:
        end = find_title(lines, section.next_title)
        if end:
            lines = lines[:end[0]]
    return lines


def contents_categories(lines: List[Tuple[int, str]]) -> List[str]:
    """The "IN THIS SECTION" box lists the categories: "EVPN | 117"."""
    names = []
    for _, text in lines:
        match = TOC_ENTRY.match(text)
        if match:
            names.append(match.group(1).strip())
    return names


def looks_like_heading(lines: List[Tuple[int, str]], index: int) -> bool:
    """Notes without contents box: a short title line right before a bullet."""
    text = lines[index][1]
    following = lines[index + 1][1] if index + 1 < len(lines) else ""
    return (
        following.startswith(BULLET) and len(text) <= 60 and text[:1].isupper()
        and not re.search(r"[.,;:\]]$", text) and not PR.search(text) and DASH not in text
    )


def read_items(lines: List[Tuple[int, str]], categories: List[str], starts_item, loose: bool = False) -> List[Item]:
    """Split a section into bullets, following the category headings between them.

    With `loose`, a paragraph ending with a PR number outside any bullet is an
    issue too: some notes forget the bullet.
    """
    known = {normalize_title(name): name for name in categories}
    items: List[Item] = []
    category = None
    item: Optional[Item] = None
    paragraph: List[Tuple[int, str]] = []
    for index, (page, text) in enumerate(lines):
        if TOC_ENTRY.match(text):
            continue
        idle = item is None or item.closed or not item.lines or has_pr(item)
        heading = known.get(normalize_title(text))
        # The contents box, when there is one, is the only reliable list of categories.
        if not heading and not known and (idle or not loose) and looks_like_heading(lines, index):
            heading = text
        if heading and (idle or not loose):
            category, item, paragraph = heading, None, []
            continue
        if text.startswith(BULLET):
            paragraph = []
            rest = text[1:].strip()
            # The bullet usually stands alone on its line: the text follows on the next one.
            opening = rest or (lines[index + 1][1] if index + 1 < len(lines) else "")
            if starts_item(item, opening):
                item = Item(page, category)
                items.append(item)
                if rest:
                    item.lines.append(rest)
            elif item is not None:
                item.closed = False
                if rest:
                    item.lines.append(rest)
            continue
        if item is None or item.closed:
            if loose:
                paragraph.append((page, text))
                if ENDS_WITH_PR.search(text):
                    item = Item(paragraph[0][0], category, [line for _, line in paragraph], closed=True)
                    items.append(item)
                    paragraph = []
                elif text.endswith("."):
                    paragraph = []
            continue
        item.lines.append(text)
        if ENDS_WITH_PR.search(text):
            item.closed = True
    return items


def join_lines(lines: List[str]) -> str:
    """Join wrapped lines; a line broken after a hyphen is one word: "rate-" + "limit"."""
    text = ""
    for line in lines:
        glued = text.endswith("-") and len(text) > 1 and text[-2] != " "
        text += line if glued or not text else f" {line}"
    return text


def clean_description(text: str) -> Tuple[str, Optional[str]]:
    """Remove the PR numbers and CVE references, and split the workaround out."""
    text = PR.sub("", text)
    text = CVE_REFERENCE.sub("", " ".join(text.split())).strip(" ,;")
    text = re.sub(r"\s+([.,;:])", r"\1", text)
    parts = WORKAROUND.split(text, maxsplit=1)
    workaround = parts[1].strip() if len(parts) > 1 else None
    return parts[0].strip(), workaround or None


def first_sentence(text: str) -> str:
    """The summary of a change: its title when it has one, else its first sentence."""
    text = " ".join(text.split())
    head = text.split(DASH, 1)[0] if DASH in text[:MAX_SUMMARY] else re.split(r"(?<=[.!?])\s+(?=[A-Z])", text)[0]
    head = re.sub(r"\s*\[See [^\]]*\]?\s*$", "", head).strip()
    if len(head) <= MAX_SUMMARY:
        return head
    return head[:MAX_SUMMARY].rsplit(" ", 1)[0] + "…"


def has_pr(item: Item) -> bool:
    return any(PR.search(line) for line in item.lines)


def issue_starts(item: Optional[Item], rest: str) -> bool:
    """A bullet inside an issue that has no PR yet is a list within that issue."""
    return item is None or item.closed or not item.lines or has_pr(item)


def change_starts(item: Optional[Item], rest: str) -> bool:
    """A change opens with its title and a dash; other bullets list its details."""
    return item is None or not item.lines or DASH in rest[:150] or not any(DASH in line for line in item.lines[:3])


def pr_pages(lines: List[Tuple[int, str]]) -> Dict[str, int]:
    """Each PR number of the lines, with the page where it first shows; "PR" may end a line."""
    found: Dict[str, int] = {}
    text, starts = "", []
    for page, line in lines:
        starts.append((len(text), page))
        text += line + "\n"
    for match in PR.finditer(text):
        page = next(page for offset, page in reversed(starts) if offset <= match.start())
        found.setdefault(match.group(1), page)
    return found


def parse_issues(doc: fitz.Document, section: Section, findings: List[dict], listed: Dict[str, Tuple[str, str]],
                 link) -> List[dict]:
    lines = section_lines(doc, section)
    where = f"{section.family} / {section.title}"
    for bug_id, page in pr_pages(lines).items():
        listed.setdefault(bug_id, (link(page), where))
    categories = section.categories + contents_categories(lines)
    observations = []
    for item in read_items(lines, categories, issue_starts, loose=True):
        raw = join_lines(item.lines)
        ids = list(dict.fromkeys(PR.findall(raw)))
        if not ids:
            # Mostly limitations without PR: nothing to follow from a version to the next.
            continue
        if VULNERABILITY.search(raw):
            findings.append(finding("left_out", "security", link(item.page), where, ids, "a vulnerability fix in an issue list"))
            continue
        description, workaround = clean_description(raw)
        for bug_id in ids:
            observation = {
                "bug_id": bug_id,
                "status": section.kind,
                "family": section.family,
                "category": item.category,
                "description": description,
                "workaround": workaround,
                "page": item.page,
            }
            if section.release:
                observation["release"] = section.release
            observations.append(observation)
    # A PR number of the section that no item holds is "unaccounted" in the report.
    return observations


def parse_changes(doc: fitz.Document, section: Section) -> List[list]:
    lines = section_lines(doc, section)
    categories = section.categories + contents_categories(lines)
    rows = []
    for item in read_items(lines, categories, change_starts):
        text = join_lines(item.lines)
        if len(text) < 20:
            continue
        rows.append([section.family, item.category, first_sentence(text), item.page])
    return rows


def parse_date(text: str, anchored: bool = False) -> Optional[str]:
    for pattern, layout in ((r"\d{1,2} [A-Z][a-z]+ \d{4}", "%d %B %Y"), (r"\d{1,2}-[A-Z][a-z]{2}-\d{2}", "%d-%b-%y")):
        match = re.match(rf"\s*{pattern}", text) if anchored else re.search(pattern, text)
        if match:
            try:
                return datetime.strptime(match.group(0).strip(), layout).strftime("%Y-%m-%d")
            except ValueError:
                return None
    return None


def revision_dates(doc: fitz.Document) -> Tuple[Optional[str], Optional[str], Optional[int]]:
    """First and last dates of the "Revision History" chapter, and its page."""
    page = next((page for level, title, page in doc.get_toc() if title.strip() == "Revision History"), None)
    if not page:
        return None, None, None
    text = "\n".join(doc[number].get_text() for number in range(page - 1, len(doc)))
    text = text.split("Revision History", 1)[-1]
    # Newest first, one line per revision opening with its date. Order beats the
    # values: the notes hold typos, as a revision dated a year before the previous one.
    today = datetime.now().strftime("%Y-%m-%d")
    dates = [date for date in (parse_date(line, anchored=True) for line in text.splitlines()) if date and date <= today]
    if not dates:
        return None, None, page
    return dates[-1], dates[0], page


def extract_notices(doc: fitz.Document) -> List[list]:
    """The [family, title, page] of the upgrade chapters, worth reading before an upgrade."""
    notices = []
    family = None
    for level, title, page in doc.get_toc():
        title = " ".join(title.split())
        if level == 1:
            match = FAMILY_CHAPTER.search(title)
            family = canonical_family(match.group(1)) if match else None
            if not match and UPGRADE_CHAPTER.search(title):
                notices.append([None, title, page])
        elif level == 2 and UPGRADE_CHAPTER.search(title):
            notices.append([family, title, page])
    return notices


def chapter_models(doc: fitz.Document) -> List[str]:
    """Old Evolved notes name their chapters after models: "ACX7100-32C and ACX7509 Devices"."""
    titles = [title for level, title, _ in doc.get_toc() if level == 1 and FAMILY_CHAPTER.search(title)]
    return sorted({model for title in titles for model in models_in(title)})


def parse_pdf(path: Path, url: str = "") -> Document:
    """Read a Release Notes PDF; `url` is its official address, for the report to point to a page."""
    doc = fitz.open(path)

    def link(page: int) -> str:
        return f"{url}#page={page}"

    findings: List[dict] = []
    listed: Dict[str, Tuple[str, str]] = {}
    headings: Dict[str, bool] = {}
    sections, families = find_sections(doc)
    if not families:
        findings.append(finding("not_understood", "no_family", url, "", [], "no chapter of a known product family"))
    observations: List[dict] = []
    changes: List[list] = []
    for section in sections:
        if section.family and section.kind == "changed":
            changes.extend(parse_changes(doc, section))
        elif section.family and section.kind:
            observations.extend(parse_issues(doc, section, findings, listed, link))
        elif section.kind != "changed" and (section.kind or ISSUE_SECTION.search(section.title)):
            # Issues the code does not read: a family it does not know, or a title it does not know.
            where = " / ".join(part for part in (section.family or section.chapter, section.title) if part)
            found = pr_pages(section_lines(doc, section))
            for bug_id, page in found.items():
                listed.setdefault(bug_id, (link(page), where))
            if found and not section.family:
                findings.append(finding("not_understood", "family_unknown", link(section.first_page), where, list(found),
                                        "issues of a chapter that names no product family the code knows"))
            elif found:
                findings.append(finding("not_understood", "status_unknown", link(section.first_page), where, list(found),
                                        "a section of issues whose title says neither open, resolved nor limitation"))
    if not observations:
        findings.append(finding("not_understood", "no_issue", url, "", [], "no issue read in the PDF"))
    released, revised, page = revision_dates(doc)
    if not released:
        findings.append(finding("not_understood", "no_revision_history", link(page) if page else url, "Revision History", [],
                                "no dated revision: the release date is unknown"))
    notices = extract_notices(doc)
    for level, title, _ in doc.get_toc():
        title = " ".join(title.replace("’", "'").split())
        if level > 2 or FRAME.match(title):
            continue
        chapter = FAMILY_CHAPTER.search(title)
        used = (bool(chapter and canonical_family(chapter.group(1))) or bool(section_kind(title))
                or bool(UPGRADE_CHAPTER.search(title)) or (title == "Revision History" and bool(released)))
        headings[title] = headings.get(title, False) or used
    text = "\n".join(sheet.get_text() for sheet in doc)
    prose = set(PR.findall(text)) - set(listed)
    return Document(
        released=released,
        revised=revised,
        families=families,
        models=chapter_models(doc),
        observations=observations,
        changes=changes,
        notices=notices,
        findings=findings,
        pages={"revisions": page},
        listed=listed,
        headings=headings,
        prose=prose,
    )
