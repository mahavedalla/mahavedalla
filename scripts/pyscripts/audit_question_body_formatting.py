
from pathlib import Path
import re

# --------------------------------------------------
# Paths
# --------------------------------------------------

ROOT = Path(__file__).resolve().parents[2]
QUESTIONS_DIR = ROOT / "questions"
REPORT_DIR = ROOT / "scripts" / "md"
REPORT_FILE = REPORT_DIR / "question_body_formatting_report.md"


# --------------------------------------------------
# Expected Markdown structure
# --------------------------------------------------

QUESTION_HEADING_PATTERN = re.compile(r"^# .+\S$")
BIBLIOGRAPHY_HEADING = "## Bibliography"
COMMENT_OPEN = "<!-- "
COMMENT_CLOSE = "-->"


# --------------------------------------------------
# Helpers
# --------------------------------------------------

def extract_body(text):
    """
    Extract the body after the closing front-matter delimiter.

    Front matter is not inspected or validated. Files without
    an identifiable opening and closing delimiter are skipped.
    """
    lines = text.splitlines()

    if not lines or lines[0].strip() != "---":
        return None

    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return lines[index + 1:]

    return None


def find_line(lines, start, end, expected):
    """Find the first line matching expected between start and end."""
    for index in range(start, end):
        if lines[index].strip() == expected:
            return index
    return None


def inspect_body(body_lines):
    issues = []

    # Find the first nonblank line in the body.
    first_content_line = next(
        (i for i, line in enumerate(body_lines) if line.strip()),
        None
    )

    if first_content_line is None:
        return ["Body is empty"]

    # --------------------------------------------------
    # Question heading
    # --------------------------------------------------

    question_heading = None

    if QUESTION_HEADING_PATTERN.fullmatch(
        body_lines[first_content_line].strip()
    ):
        question_heading = first_content_line
    else:
        issues.append(
            "Question heading is missing or non-standard "
            "(expected # followed by the question text as "
            "the first nonblank body line)"
        )

    # --------------------------------------------------
    # Bibliography heading
    # --------------------------------------------------

    search_start = (
        question_heading + 1
        if question_heading is not None
        else first_content_line
    )

    bibliography = find_line(
        body_lines,
        search_start,
        len(body_lines),
        BIBLIOGRAPHY_HEADING
    )

    if bibliography is None:
        issues.append(
            "Missing or non-standard Bibliography heading "
            "(expected ## Bibliography after the question heading)"
        )

    # --------------------------------------------------
    # Notes HTML comment scaffold
    # --------------------------------------------------

    comment_search_start = (
        bibliography + 1
        if bibliography is not None
        else search_start
    )

    comment_open = None

    for i in range(comment_search_start, len(body_lines)):
        if body_lines[i].strip() == "<!--":
            comment_open = i
            break

    if comment_open is None:
        issues.append("Missing HTML comment opener for Notes scaffold")
        return issues

    # The opener must contain exactly one trailing space.
    if body_lines[comment_open] != COMMENT_OPEN:
        issues.append(
            "Non-standard HTML comment opener "
            "(expected exactly <!-- followed by one space)"
        )

    # Find the closing delimiter.
    comment_close = find_line(
        body_lines,
        comment_open + 1,
        len(body_lines),
        COMMENT_CLOSE
    )

    if comment_close is None:
        issues.append("Missing HTML comment closing delimiter -->")
        return issues

    # Find Notes: within the comment.
    notes_label = find_line(
        body_lines,
        comment_open + 1,
        comment_close,
        "Notes:"
    )

    if notes_label is None:
        issues.append("Missing Notes: label inside the HTML comment")

    # --------------------------------------------------
    # Check section order
    # --------------------------------------------------

    if bibliography is not None and bibliography >= comment_open:
        issues.append(
            "Notes comment opener occurs before Bibliography heading"
    )

    if notes_label is not None and notes_label >= comment_close:
        issues.append("Notes: label occurs after the comment closing delimiter")

    return issues


# --------------------------------------------------
# Main audit
# --------------------------------------------------

def main():
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    markdown_files = sorted(
        path for path in QUESTIONS_DIR.rglob("*")
        if path.is_file() and path.suffix.lower() == ".md"
    )

    files_inspected = 0
    files_skipped = 0
    files_with_issues = []

    for path in markdown_files:
        try:
            text = path.read_text(encoding="utf-8")
        except Exception as error:
            files_skipped += 1
            files_with_issues.append(
                (path, [f"Could not read file: {error}"])
            )
            continue

        body = extract_body(text)

        if body is None:
            files_skipped += 1
            continue

        files_inspected += 1
        issues = inspect_body(body)

        if issues:
            files_with_issues.append((path, issues))

    # --------------------------------------------------
    # Write report
    # --------------------------------------------------

    lines = [
        "# Question Body Formatting Audit",
        "",
        "This report checks Markdown body structure only.",
        "Front matter fields and YAML content are not audited.",
        "Bibliography and Notes contents are not inspected.",
        "",
        "## Summary",
        "",
        f"- Markdown files found: {len(markdown_files)}",
        f"- Files inspected: {files_inspected}",
        f"- Files skipped: {files_skipped}",
        f"- Files with reported issues: {len(files_with_issues)}",
        "",
        "## Files Requiring Review",
        "",
    ]

    if not files_with_issues:
        lines.append("No formatting issues found.")
    else:
        for path, issues in files_with_issues:
            relative_path = path.relative_to(ROOT).as_posix()

            lines.append(f"### `{relative_path}`")
            lines.append("")

            for issue in issues:
                lines.append(f"- {issue}")

            lines.append("")

    REPORT_FILE.write_text(
        "\n".join(lines) + "\n",
        encoding="utf-8"
    )

    print("Audit complete.")
    print(f"Markdown files found: {len(markdown_files)}")
    print(f"Files inspected: {files_inspected}")
    print(f"Files skipped: {files_skipped}")
    print(f"Files with issues: {len(files_with_issues)}")
    print(f"Report saved to: {REPORT_FILE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
