"""Checks that docs/STATUS.md (AATM-2dfea077) agrees with the sources it summarises.

The counts in the status report are derived from docs/IMPLEMENTATION_STATUS.md,
docs/ACCEPTANCE.md and a snapshot of the pull-request list. These tests re-derive
the counts from the documents in the repository, so a stale or hand-edited table
fails CI. The GitHub pull-request snapshot cannot be re-fetched offline, so only
its internal consistency is asserted here.

Standard library only, so the CI ``check`` job runs this without extra installs.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
STATUS_DOC = REPO_ROOT / "docs" / "STATUS.md"
IMPL_DOC = REPO_ROOT / "docs" / "IMPLEMENTATION_STATUS.md"
ACCEPTANCE_DOC = REPO_ROOT / "docs" / "ACCEPTANCE.md"

STATUS_VOCABULARY = ("Complete", "Partial", "Not started", "Blocked", "Deferred")
COLUMNS = ("Complete", "Partial", "Not started", "Blocked", "Deferred")


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _data_rows(lines: list[str]) -> list[list[str]]:
    """Markdown table rows, without separator lines (``|---|``)."""
    return [
        _cells(line) for line in lines if line.startswith("|") and not re.match(r"^\|\s*-", line)
    ]


def _split_implementation_status() -> tuple[list[list[str]], list[list[str]]]:
    """Return (feature rows, document rows) of docs/IMPLEMENTATION_STATUS.md."""
    lines = IMPL_DOC.read_text(encoding="utf-8").splitlines()
    doc_start = next(i for i, line in enumerate(lines) if line.startswith("| Document |"))
    return _data_rows(lines[:doc_start]), _data_rows(lines[doc_start:])


def _count_status_rows(rows: list[list[str]]) -> Counter[str]:
    """Count rows by the status cell (column 1); header rows match no status word."""
    counts: Counter[str] = Counter()
    for cells in rows:
        if len(cells) > 1 and cells[1] in STATUS_VOCABULARY:
            counts[cells[1]] += 1
    return counts


def _open_feature_names() -> list[str]:
    feature_rows, doc_rows = _split_implementation_status()
    return [
        cells[0]
        for cells in feature_rows + doc_rows
        if len(cells) > 1 and cells[1] in ("Partial", "Not started")
    ]


def _status_md_lines() -> list[str]:
    return STATUS_DOC.read_text(encoding="utf-8").splitlines()


def _scope_row(scope: str) -> dict[str, int]:
    """Parse a 'Scope | Complete | … | Total' row of docs/STATUS.md into a dict."""
    lines = _status_md_lines()
    header = _cells(next(line for line in lines if line.startswith("| Scope |")))
    row = _cells(next(line for line in lines if line.startswith(f"| {scope} |")))
    return {name: int(value) for name, value in zip(header[1:], row[1:], strict=True)}


def _section(prefix: str, path: Path = STATUS_DOC) -> list[str]:
    """Lines of one top-level '## N.' section, up to the next top-level heading."""
    lines = path.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(prefix))
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")),
        len(lines),
    )
    return lines[start:end]


def _expected_scope(counts: Counter[str]) -> dict[str, int]:
    expected = {column: counts.get(column, 0) for column in COLUMNS}
    expected["Total"] = sum(counts.values())
    return expected


def test_feature_counts_match_implementation_status() -> None:
    feature_rows, _ = _split_implementation_status()
    assert _scope_row("Features") == _expected_scope(_count_status_rows(feature_rows))


def test_doc_counts_match_implementation_status() -> None:
    _, doc_rows = _split_implementation_status()
    assert _scope_row("Docs") == _expected_scope(_count_status_rows(doc_rows))


def test_acceptance_matrix_counts_match_status_report() -> None:
    counts: Counter[str] = Counter()
    for line in _section("## 2.", ACCEPTANCE_DOC):
        if not line.startswith("|"):
            continue
        match = re.search(r"`(Complete|Partially Complete|Deferred \(SPEC §2\.2\))`", line)
        if match is None:
            continue
        label = match.group(1)
        if label == "Partially Complete":
            counts["Partial"] += 1
        elif label.startswith("Deferred"):
            counts["Deferred"] += 1
        else:
            counts["Complete"] += 1
    # Scoped to ACCEPTANCE.md §2 (the requirement matrix); §3 journeys are excluded.
    assert counts == Counter({"Complete": 17, "Partial": 1, "Deferred": 1})
    assert _scope_row("Acceptance matrix §2") == _expected_scope(counts)


def test_every_partial_or_not_started_row_is_named_in_status_report() -> None:
    text = STATUS_DOC.read_text(encoding="utf-8")
    missing = [name for name in _open_feature_names() if name not in text]
    assert missing == [], f"STATUS.md does not name these open rows: {missing}"


def test_pull_request_state_counts_add_up() -> None:
    states: dict[str, int] = {}
    for line in _section("## 4."):
        if not line.startswith("|"):
            continue
        cells = _cells(line)
        if len(cells) == 2 and cells[0].strip("*") in ("MERGED", "CLOSED", "OPEN", "Total"):
            states[cells[0].strip("*")] = int(cells[1].strip("*"))

    assert set(states) == {"MERGED", "CLOSED", "OPEN", "Total"}
    assert states["MERGED"] + states["CLOSED"] + states["OPEN"] == states["Total"] == 71


def test_open_pull_requests_are_listed_and_classified() -> None:
    open_rows = [_cells(line) for line in _section("## 4.") if line.startswith("| #")]

    assert len(open_rows) == 7
    assert {cells[0] for cells in open_rows} == {
        "#74",
        "#75",
        "#73",
        "#72",
        "#71",
        "#52",
        "#44",
    }
    ready = [cells for cells in open_rows if "جاهز للمراجعة" in cells[-1]]
    blocked = [cells for cells in open_rows if cells[-1].startswith("محجوب")]
    assert [cells[0] for cells in ready] == ["#74"]
    assert len(blocked) == 6


def test_report_states_approximation_and_required_sections() -> None:
    text = STATUS_DOC.read_text(encoding="utf-8")
    assert "تقريبي" in text
    headings = [line for line in _status_md_lines() if line.startswith("## ")]
    for number in range(1, 13):
        assert any(line.startswith(f"## {number}.") for line in headings), number
