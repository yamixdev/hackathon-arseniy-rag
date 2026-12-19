"""Verify extracted source coverage independently of parser execution."""


def check_complete(
    record: dict,
    blocks: list[dict],
    blank_pages: tuple[int, ...],
    warnings: list[str],
    complete: bool,
) -> bool:
    """Reject uncovered pages or sheets while retaining actionable diagnostics."""
    if record["format"] == "pdf":
        expected = set(range(1, record["pages"] + 1))
        populated = {page for b in blocks for page in b["source_pages"]}
        missing = sorted(expected - populated - set(blank_pages))
        if missing:
            warnings.append(f"PDF pages without extracted content: {missing}")
            complete = False
        if blank_pages:
            warnings.append(f"Manually verified blank pages: {sorted(blank_pages)}")
    if any(len(block["source_pages"]) > 1 for block in blocks):
        warnings.append("Multi-page blocks use their first page in the backend index")
    if record["format"] == "xlsx":
        expected_sheets = {s["name"] for s in record["sheets"] if s["nonempty_cells"]}
        missing_sheets = expected_sheets - {b["section"] for b in blocks}
        if missing_sheets:
            complete = False
            warnings.append(f"Missing worksheets: {sorted(missing_sheets)}")
        if any(s["formulas_without_cache"] for s in record["sheets"]):
            warnings.append("Some formulas have no saved result; no recalculation performed")
    return complete
