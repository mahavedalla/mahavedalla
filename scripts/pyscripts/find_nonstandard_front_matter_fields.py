
#!/usr/bin/env python3
"""
Audit front-matter fields across all Mahavedalla questions.

Scans:
    questions/**/*.md

Report:
    scripts/md/nonstandard_front_matter_fields.md

This script is read-only. It never modifies Markdown files.
"""

import sys
from pathlib import Path

try:
    import yaml
except ImportError:
    sys.exit(
        "Missing dependency: PyYAML\n"
        "Install it with: python3 -m pip install PyYAML"
    )


# Exact standard fields, in their preferred order.
STANDARD_FIELDS = [
    "Question",
    "Category",
    "Tags",
    "Sutta References",
    "Date Entered",
    "Last Revised",
    "Review Status",
    "Level",
    "Priority",
    "Number",
    "Draft",
]


def read_front_matter(path):
    """Return metadata and a status for one Markdown file."""

    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        return None, f"Read error: {exc}"

    lines = text.splitlines()

    if not lines or lines[0].strip() != "---":
        return None, "Missing opening delimiter"

    closing_index = next(
        (
            index
            for index, line in enumerate(lines[1:], start=1)
            if line.strip() == "---"
        ),
        None,
    )

    if closing_index is None:
        return None, "Missing closing delimiter"

    raw_front_matter = "\n".join(lines[1:closing_index])

    try:
        metadata = yaml.safe_load(raw_front_matter)
    except yaml.YAMLError as exc:
        message = str(exc).splitlines()[0]
        return None, f"Invalid YAML: {message}"

    if metadata is None:
        return None, "Empty front matter"

    if not isinstance(metadata, dict):
        return None, "Front matter is not a key-value mapping"

    metadata = {
        str(key): value
        for key, value in metadata.items()
    }

    return metadata, "OK"


def main():
    root = Path(__file__).resolve().parents[2]
    questions_dir = root / "questions"
    output_path = (
        root / "scripts" / "md"
        / "nonstandard_front_matter_fields.md"
    )

    if not questions_dir.is_dir():
        sys.exit(
            f"Error: questions directory not found: {questions_dir}"
        )

    files = sorted(
        (
            path
            for path in questions_dir.rglob("*")
            if path.is_file() and path.suffix.lower() == ".md"
        ),
        key=lambda path: path.as_posix().casefold(),
    )

    findings = []
    uniform_count = 0

    for path in files:
        relative_path = path.relative_to(root).as_posix()
        metadata, status = read_front_matter(path)

        if status != "OK":
            findings.append({
                "path": relative_path,
                "status": status,
            })
            continue

        actual_fields = list(metadata.keys())
        actual_set = set(actual_fields)
        standard_set = set(STANDARD_FIELDS)

        missing = [
            field for field in STANDARD_FIELDS
            if field not in actual_set
        ]

        unexpected = [
            field for field in actual_fields
            if field not in standard_set
        ]

        order_incorrect = (
            not missing
            and not unexpected
            and actual_fields != STANDARD_FIELDS
        )

        if missing or unexpected or order_incorrect:
            findings.append({
                "path": relative_path,
                "missing": missing,
                "unexpected": unexpected,
                "order_incorrect": order_incorrect,
                "actual_fields": actual_fields,
            })
        else:
            uniform_count += 1

    # Build the Markdown report.
    report = [
        "# Nonstandard Front Matter Fields",
        "",
        "Audit of metadata fields across all Markdown questions.",
        "",
        "## Summary",
        "",
        f"- Markdown files scanned: {len(files)}",
        f"- Files with uniform metadata: {uniform_count}",
        f"- Files requiring review: {len(findings)}",
        "",
        "## Files Requiring Review",
        "",
    ]

    if not findings:
        report.append("All files have the exact standard metadata fields and order.")
    else:
        for item in findings:
            report.append(f"### `{item['path']}`")
            report.append("")

            if "status" in item:
                report.append(f"- **Front-matter problem:** {item['status']}")
                report.append("")
                continue

            if item["missing"]:
                report.append(
                    "- **Missing fields:** "
                    + ", ".join(f"`{field}`" for field in item["missing"])
                )

            if item["unexpected"]:
                report.append(
                    "- **Unexpected fields:** "
                    + ", ".join(f"`{field}`" for field in item["unexpected"])
                )

            if item["order_incorrect"]:
                report.append("- **Field order differs from standard order.**")
                report.append(
                    "- Actual order: "
                    + ", ".join(f"`{field}`" for field in item["actual_fields"])
                )

            report.append("")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        "\n".join(report) + "\n",
        encoding="utf-8",
    )

    print(f"Markdown files scanned: {len(files)}")
    print(f"Files with uniform metadata: {uniform_count}")
    print(f"Files requiring review: {len(findings)}")
    print(f"\nReport written to: {output_path}")


if __name__ == "__main__":
    main()
