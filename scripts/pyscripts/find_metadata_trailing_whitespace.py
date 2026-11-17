
from pathlib import Path
import argparse
import re
from collections import Counter


ROOT = Path(__file__).resolve().parents[2]
QUESTIONS_DIR = ROOT / "questions"
REPORT_PATH = (
    ROOT / "scripts" / "md" / "metadata_trailing_whitespace_report.md"
)

EXCLUDED_FIELDS = {
    "Question",
    "Date Entered",
    "Last Revised",
    "Review Status",
    "Draft",
}

FIELD_PATTERN = re.compile(r"^([A-Za-z][A-Za-z0-9 _-]*):")
TRAILING_PATTERN = re.compile(r"[ \t]+$")


def split_line_ending(raw_line):
    """Separate line content from its original line ending."""
    if raw_line.endswith("\r\n"):
        return raw_line[:-2], "\r\n"
    if raw_line.endswith("\n") or raw_line.endswith("\r"):
        return raw_line[:-1], raw_line[-1:]
    return raw_line, ""


def read_lines(path):
    """Read a file while preserving its original line endings."""
    with path.open(
        "r", encoding="utf-8-sig", errors="replace", newline=""
    ) as handle:
        return handle.readlines()


def write_lines(path, lines):
    """Write lines without translating their line endings."""
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        handle.writelines(lines)


def inspect_file(path, apply_changes=False):
    """Inspect eligible front matter and optionally clean its whitespace."""
    original_lines = read_lines(path)
    updated_lines = original_lines.copy()

    findings = []
    inside_front_matter = False
    front_matter_seen = False
    changed = False

    for index, raw_line in enumerate(original_lines):
        line, eol = split_line_ending(raw_line)
        line_number = index + 1

        if index == 0 and line.strip() == "---":
            inside_front_matter = True
            front_matter_seen = True
            continue

        if not inside_front_matter:
            continue

        if line.strip() == "---":
            break

        field_match = FIELD_PATTERN.match(line)
        if not field_match:
            continue

        field_name = field_match.group(1).strip()

        if field_name in EXCLUDED_FIELDS:
            continue

        whitespace_match = TRAILING_PATTERN.search(line)
        if not whitespace_match:
            continue

        trailing = whitespace_match.group()

        findings.append({
            "file": path.relative_to(ROOT).as_posix(),
            "line": line_number,
            "field": field_name,
            "spaces": trailing.count(" "),
            "tabs": trailing.count("\t"),
        })

        if apply_changes:
            updated_lines[index] = (
                line[:whitespace_match.start()] + eol
            )
            changed = True

    if apply_changes and changed:
        write_lines(path, updated_lines)

    status = (
        "UPDATED" if apply_changes and changed
        else "WOULD UPDATE" if findings
        else "UNCHANGED"
    )

    return findings, front_matter_seen, status


def inspect_comment_openers(path, apply_changes=False):
    """Find exact '<!-- ' occurrences and optionally remove the space."""
    original_lines = read_lines(path)
    updated_lines = original_lines.copy()

    findings = []
    changed = False

    for index, raw_line in enumerate(original_lines):
        line, eol = split_line_ending(raw_line)

        if "<!-- " not in line:
            continue

        findings.append({
            "file": path.relative_to(ROOT).as_posix(),
            "line": index + 1,
            "text": line,
        })

        if apply_changes:
            updated_lines[index] = line.replace("<!-- ", "<!--") + eol
            changed = True

    if apply_changes and changed:
        write_lines(path, updated_lines)

    return findings, changed


def build_report(
    files,
    file_statuses,
    metadata_findings,
    comment_findings,
    files_without_front_matter,
    mode,
):
    """Build the Markdown report."""
    field_counts = Counter(
        finding["field"] for finding in metadata_findings
    )

    status_counts = Counter(status for _, status in file_statuses)

    report = [
        "# Metadata Trailing Whitespace Audit",
        "",
        "Read-only unless an apply option was used.",
        "",
        f"- Mode: {mode}",
        f"- Markdown files inspected: {len(files)}",
        f"- Metadata findings: {len(metadata_findings)}",
        f"- Comment opener occurrences found: {len(comment_findings)}",
        f"- Files updated: {status_counts['UPDATED']}",
        f"- Files that would be updated: {status_counts['WOULD UPDATE']}",
        f"- Files unchanged: {status_counts['UNCHANGED']}",
        f"- Files without front matter: {len(files_without_front_matter)}",
        "",
        "## File statuses",
        "",
        "| Status | File |",
        "|---|---|",
    ]

    for path, status in file_statuses:
        report.append(
            f"| **{status}** | "
            f"`{path.relative_to(ROOT).as_posix()}` |"
        )

    report.extend(["", "## Excluded metadata fields", ""])
    report.extend(f"- `{field}`" for field in sorted(EXCLUDED_FIELDS))

    report.extend(["", "## Metadata findings by field", ""])

    if field_counts:
        report.extend([
            "| Field | Findings |",
            "|---|---:|",
        ])
        for field, count in sorted(field_counts.items()):
            report.append(f"| `{field}` | {count} |")
    else:
        report.append("No matching metadata whitespace found.")

    report.extend(["", "## Detailed metadata findings", ""])

    if metadata_findings:
        report.extend([
            "| File | Line | Field | Spaces | Tabs |",
            "|---|---:|---|---:|---:|",
        ])
        for finding in metadata_findings:
            report.append(
                f"| `{finding['file']}` | {finding['line']} "
                f"| `{finding['field']}` | {finding['spaces']} "
                f"| {finding['tabs']} |"
            )
    else:
        report.append("No metadata findings.")

    report.extend([
        "",
        "## HTML comment opener findings",
        "",
        "The exact sequence `<!-- ` is reported below. In apply mode, "
        "its space is removed.",
        "",
    ])

    if comment_findings:
        report.extend([
            "| File | Line | Matching text |",
            "|---|---:|---|",
        ])
        for finding in comment_findings:
            safe_text = finding["text"].replace("|", "\\|")
            report.append(
                f"| `{finding['file']}` | {finding['line']} "
                f"| `{safe_text}` |"
            )
    else:
        report.append("No exact `<!-- ` occurrences found.")

    if files_without_front_matter:
        report.extend(["", "## Files without front matter", ""])
        report.extend(
            f"- `{path.relative_to(ROOT).as_posix()}`"
            for path in files_without_front_matter
        )

    report.extend([
        "",
        "## Cleanup scope",
        "",
        "- Eligible front-matter fields have trailing spaces and tabs removed.",
        "- Excluded fields are not modified by the metadata cleanup.",
        "- Markdown body content is otherwise untouched.",
        "- In apply mode, every exact `<!-- ` occurrence in selected files "
        "is changed to `<!--`.",
        "- Original line endings are preserved.",
        "",
    ])

    return "\n".join(report).rstrip() + "\n"


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Audit or clean trailing whitespace in metadata and remove "
            "spaces from exact HTML comment openers."
        )
    )

    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--sample",
        type=int,
        metavar="N",
        help="Audit the first N Markdown files without changing them.",
    )
    mode_group.add_argument(
        "--apply-sample",
        type=int,
        metavar="N",
        help="Clean the first N Markdown files alphabetically.",
    )
    mode_group.add_argument(
        "--apply",
        action="store_true",
        help="Clean all Markdown files under questions/.",
    )

    parser.add_argument(
        "--preview",
        type=int,
        default=20,
        metavar="N",
        help="Show up to N findings in the terminal (default: 20).",
    )

    args = parser.parse_args()

    if args.preview < 0:
        parser.error("--preview must be zero or greater.")
    if args.sample is not None and args.sample < 1:
        parser.error("--sample must be at least 1.")
    if args.apply_sample is not None and args.apply_sample < 1:
        parser.error("--apply-sample must be at least 1.")

    if not QUESTIONS_DIR.is_dir():
        raise SystemExit(f"Questions directory not found: {QUESTIONS_DIR}")

    all_files = sorted(QUESTIONS_DIR.rglob("*.md"))

    if args.sample is not None:
        files = all_files[:args.sample]
        apply_changes = False
        mode = f"AUDIT SAMPLE ({len(files)} files)"
    elif args.apply_sample is not None:
        files = all_files[:args.apply_sample]
        apply_changes = True
        mode = f"APPLY SAMPLE ({len(files)} files)"
    else:
        files = all_files
        apply_changes = args.apply
        mode = "APPLY FULL" if apply_changes else "AUDIT FULL"

    file_statuses = []
    metadata_findings = []
    comment_findings = []
    files_without_front_matter = []

    for path in files:
        metadata, has_front_matter, metadata_status = inspect_file(
            path, apply_changes=apply_changes
        )
        metadata_findings.extend(metadata)

        comment_results, comment_changed = inspect_comment_openers(
            path, apply_changes=apply_changes
        )
        comment_findings.extend(comment_results)

        if not has_front_matter:
            files_without_front_matter.append(path)

        if apply_changes and (metadata_status == "UPDATED" or comment_changed):
            status = "UPDATED"
        elif metadata or comment_results:
            status = "WOULD UPDATE"
        else:
            status = "UNCHANGED"

        file_statuses.append((path, status))

    report = build_report(
        files,
        file_statuses,
        metadata_findings,
        comment_findings,
        files_without_front_matter,
        mode,
    )

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(report, encoding="utf-8")

    status_counts = Counter(status for _, status in file_statuses)

    print()
    print("AUDIT COMPLETE")
    print(f"Mode: {mode}")
    print(f"Markdown files inspected: {len(files)}")
    print(f"Metadata findings: {len(metadata_findings)}")
    print(f"Comment opener occurrences: {len(comment_findings)}")
    print(f"Files updated: {status_counts['UPDATED']}")
    print(f"Files that would be updated: {status_counts['WOULD UPDATE']}")
    print(f"Files unchanged: {status_counts['UNCHANGED']}")
    print(f"Files without front matter: {len(files_without_front_matter)}")
    print(f"Report: {REPORT_PATH.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
