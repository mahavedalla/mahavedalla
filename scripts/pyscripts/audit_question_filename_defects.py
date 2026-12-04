
from pathlib import Path
from collections import defaultdict
from datetime import datetime


ROOT = Path(__file__).resolve().parents[2]
QUESTIONS_DIR = ROOT / "questions"
REPORT_DIR = ROOT / "scripts" / "md"
REPORT_FILE = REPORT_DIR / "question_filename_defects_report.md"


def inspect_filename(path):
    """Return all identifiable filename defects."""
    name = path.name
    issues = []

    if not name.lower().endswith(".md"):
        return issues

    if name.endswith(".md.md"):
        issues.append("Duplicated Markdown extension (.md.md)")

    if not name.endswith(".md"):
        issues.append("Incorrect extension capitalization")

    stem = name[:-3]

    if not stem:
        issues.append("Empty filename stem")

    if name != name.strip():
        issues.append("Leading or trailing whitespace")

    if any(char.isupper() for char in stem):
        issues.append("Uppercase letters")

    if any(mark in name for mark in ("'", "’")):
        issues.append("Apostrophe in filename")

    if "--" in stem:
        issues.append("Double hyphens")

    if stem.startswith("-"):
        issues.append("Leading hyphen")

    if stem.endswith("-"):
        issues.append("Trailing hyphen")

    if ".." in stem:
        issues.append("Consecutive periods")

    if "." in stem:
        issues.append("Unexpected period in filename stem")

    if "_" in stem:
        issues.append("Underscore instead of hyphen")

    if any(char.isspace() for char in stem):
        issues.append("Whitespace in filename")

    if not stem.startswith("whether-"):
        issues.append("Filename does not begin with 'whether-'")

    if not stem.isascii():
        issues.append("Non-ASCII character(s)")

    allowed = set("abcdefghijklmnopqrstuvwxyz0123456789-")

    if any(char not in allowed for char in stem):
        issues.append("Unsupported punctuation or special character")

    return issues


def main():
    if not QUESTIONS_DIR.is_dir():
        raise SystemExit(
            f"Questions directory not found: {QUESTIONS_DIR}"
        )

    markdown_files = sorted(
        path for path in QUESTIONS_DIR.rglob("*")
        if path.is_file() and path.suffix.lower() == ".md"
    )

    findings = []

    for path in markdown_files:
        issues = inspect_filename(path)

        if issues:
            findings.append({
                "path": path,
                "relative": path.relative_to(ROOT),
                "issues": issues,
            })

    # Check for duplicate filenames within the same folder,
    # ignoring capitalization.
    filename_groups = defaultdict(list)

    for path in markdown_files:
        key = (
            str(path.parent).casefold(),
            path.name.casefold()
        )
        filename_groups[key].append(path)

    duplicates = [
        paths for paths in filename_groups.values()
        if len(paths) > 1
    ]

    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    report = [
        "# Question Filename Defects Audit",
        "",
        "This report identifies mechanically detectable filename defects.",
        "",
        "**Read-only audit: no files were renamed, modified, or deleted.**",
        "",
        f"Audit date: {datetime.now().strftime('%m-%d-%Y %H:%M:%S')}",
        "",
        "## Summary",
        "",
        f"- Markdown files scanned: {len(markdown_files)}",
        f"- Files with filename defects: {len(findings)}",
        f"- Duplicate filename groups: {len(duplicates)}",
        "",
        "## Filename Defects",
        "",
    ]

    if findings:
        for item in findings:
            report.extend([
                f"### `{item['relative'].as_posix()}`",
                "",
            ])

            for issue in item["issues"]:
                report.append(f"- {issue}")

            report.append("")
    else:
        report.extend([
            "No filename defects found.",
            "",
        ])

    report.extend([
        "## Duplicate Filenames",
        "",
    ])

    if duplicates:
        for group in duplicates:
            report.append("### Duplicate filename group")
            report.append("")

            for path in group:
                report.append(
                    f"- `{path.relative_to(ROOT).as_posix()}`"
                )

            report.append("")
    else:
        report.extend([
            "No duplicate filename groups found.",
            "",
        ])

    REPORT_FILE.write_text(
        "\n".join(report),
        encoding="utf-8"
    )

    print("Question filename defects audit complete.")
    print(f"Markdown files scanned: {len(markdown_files)}")
    print(f"Files with filename defects: {len(findings)}")
    print(f"Duplicate filename groups: {len(duplicates)}")
    print(f"Report: {REPORT_FILE.relative_to(ROOT)}")
    print("No question files were modified.")


if __name__ == "__main__":
    main()
