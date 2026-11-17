
#!/usr/bin/env python3

"""
Reorder question front matter into the standard field order.

Default:
    Preview only; no files are modified.

Options:
    --apply-sample N
        Apply the correction to the first N eligible files.

    --apply
        Apply the correction to all eligible files.

The script preserves the original text of each field block, the YAML
front matter delimiters, and the Markdown body. It does not use a YAML
serializer to rewrite the files.
"""

import argparse
from pathlib import Path
import re

import yaml


ROOT = Path(__file__).resolve().parents[2]
QUESTIONS_DIR = ROOT / "questions"
REPORT_DIR = ROOT / "scripts" / "md"
REPORT_FILE = REPORT_DIR / "front_matter_field_order_report.md"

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

FIELD_PATTERN = re.compile(r"^([A-Za-z][A-Za-z ]*):")


def read_file_preserving_newlines(path):
    """Read a UTF-8 file without normalizing its line endings."""
    with path.open("r", encoding="utf-8", newline="") as file:
        return file.read()


def write_file_preserving_newlines(path, content):
    """Write a UTF-8 file without normalizing its line endings."""
    with path.open("w", encoding="utf-8", newline="") as file:
        file.write(content)


def split_front_matter(content):
    """
    Return the lines before, within, and after front matter.

    Returns None if the opening or closing delimiter cannot be found.
    """
    lines = content.splitlines(keepends=True)

    if not lines or lines[0].strip() != "---":
        return None

    closing_index = None

    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            closing_index = index
            break

    if closing_index is None:
        return None

    before = lines[:1]
    front_matter = lines[1:closing_index]
    after = lines[closing_index:]

    return before, front_matter, after


def inspect_front_matter(front_matter_lines):
    """
    Validate the front matter and identify its field blocks.

    Only files with exactly the standard fields, each appearing once,
    and without ambiguous top-level content are eligible.
    """
    raw_front_matter = "".join(front_matter_lines)

    try:
        data = yaml.safe_load(raw_front_matter)
    except yaml.YAMLError:
        return None, "Invalid YAML"

    if not isinstance(data, dict):
        return None, "Front matter is not a YAML mapping"

    if set(data.keys()) != set(STANDARD_FIELDS):
        return None, "Field set is not exactly the standard set"

    # Locate the beginning of each standard field.
    field_positions = {}

    for index, line in enumerate(front_matter_lines):
        match = FIELD_PATTERN.match(line)

        if not match:
            continue

        field_name = match.group(1)

        if field_name in STANDARD_FIELDS:
            field_positions.setdefault(field_name, []).append(index)

    # Every standard field must appear exactly once.
    for field in STANDARD_FIELDS:
        positions = field_positions.get(field, [])

        if len(positions) != 1:
            return None, f"Field '{field}' does not appear exactly once"

    # Ensure there is no ambiguous top-level content between fields.
    all_positions = sorted(
        (positions[0], field)
        for field, positions in field_positions.items()
    )

    if all_positions[0][0] != 0:
        leading_content = front_matter_lines[:all_positions[0][0]]

        if any(line.strip() for line in leading_content):
            return None, "Unexpected content before first field"

    for position, field in all_positions:
        next_positions = [
            next_position
            for next_position, _ in all_positions
            if next_position > position
        ]

        end = min(next_positions) if next_positions else len(front_matter_lines)

        for line in front_matter_lines[position + 1:end]:
            if line.strip() and not line[0].isspace():
                return None, "Ambiguous top-level content between fields"

    # Extract each field together with its following lines.
    blocks = {}

    for index, (start, field) in enumerate(all_positions):
        if index + 1 < len(all_positions):
            end = all_positions[index + 1][0]
        else:
            end = len(front_matter_lines)

        blocks[field] = front_matter_lines[start:end]

    current_order = [field for _, field in all_positions]

    return {
        "blocks": blocks,
        "current_order": current_order,
    }, None


def process_file(path):
    """Inspect one file and return its proposed reordered content."""
    try:
        original = read_file_preserving_newlines(path)
    except (OSError, UnicodeError) as error:
        return None, f"Read error: {error}"

    parts = split_front_matter(original)

    if parts is None:
        return None, "Missing or invalid front matter delimiters"

    before, front_matter, after = parts

    result, error = inspect_front_matter(front_matter)

    if error:
        return None, error

    current_order = result["current_order"]

    if current_order == STANDARD_FIELDS:
        return None, "Already in standard order"

    reordered_front_matter = []

    for field in STANDARD_FIELDS:
        reordered_front_matter.extend(result["blocks"][field])

    new_content = (
        "".join(before)
        + "".join(reordered_front_matter)
        + "".join(after)
    )

    return {
        "original": original,
        "new_content": new_content,
        "old_order": current_order,
    }, None


def main():
    parser = argparse.ArgumentParser(
        description="Reorder question front matter fields."
    )

    mode = parser.add_mutually_exclusive_group()

    mode.add_argument(
        "--apply-sample",
        type=int,
        metavar="N",
        help="Apply the correction to the first N eligible files.",
    )

    mode.add_argument(
        "--apply",
        action="store_true",
        help="Apply the correction to all eligible files.",
    )

    args = parser.parse_args()

    if args.apply_sample is not None and args.apply_sample < 1:
        parser.error("--apply-sample must be at least 1")

    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    markdown_files = sorted(
        path
        for path in QUESTIONS_DIR.rglob("*")
        if path.is_file() and path.suffix.lower() == ".md"
    )

    eligible = []
    skipped = {}
    already_standard = 0

    for path in markdown_files:
        result, error = process_file(path)

        if error == "Already in standard order":
            already_standard += 1
            continue

        if error:
            skipped.setdefault(error, []).append(path)
            continue

        eligible.append({
            "path": path,
            "result": result,
        })

    # Determine which files, if any, will actually be modified.
    if args.apply:
        selected = eligible
        mode_name = "FULL APPLICATION"
    elif args.apply_sample is not None:
        selected = eligible[:args.apply_sample]
        mode_name = f"SAMPLE APPLICATION ({args.apply_sample} requested)"
    else:
        selected = []
        mode_name = "PREVIEW ONLY"

    changed_paths = []

    for item in selected:
        path = item["path"]
        result = item["result"]

        write_file_preserving_newlines(path, result["new_content"])
        changed_paths.append(path)

    # Build the report.
    report = [
        "# Front Matter Field Order Report",
        "",
        f"Mode: **{mode_name}**",
        "",
        f"- Markdown files scanned: {len(markdown_files)}",
        f"- Files already in standard order: {already_standard}",
        f"- Files eligible for reordering: {len(eligible)}",
        f"- Files modified in this run: {len(changed_paths)}",
        f"- Files skipped: {sum(len(paths) for paths in skipped.values())}",
        "",
    ]

    if args.apply_sample is not None and len(selected) < args.apply_sample:
        report.append(
            f"Note: Only {len(selected)} eligible files were available "
            f"for the requested sample of {args.apply_sample}."
        )
        report.append("")

    if eligible:
        if args.apply:
            heading = "## Files Reordered"
        elif args.apply_sample is not None:
            heading = "## Files Reordered in This Sample"
        else:
            heading = "## Files That Would Be Reordered"

        report.extend([heading, ""])

        for item in eligible:
            path = item["path"]
            result = item["result"]
            relative_path = path.relative_to(ROOT).as_posix()

            if path in changed_paths:
                status = "MODIFIED"
            else:
                status = "NOT MODIFIED"

            report.extend([
                f"### {relative_path}",
                "",
                f"- Status: {status}",
                f"- Previous order: {', '.join(result['old_order'])}",
                f"- New order: {', '.join(STANDARD_FIELDS)}",
                "",
            ])

    if skipped:
        report.extend(["## Skipped Files", ""])

        for reason, paths in sorted(skipped.items()):
            report.extend([
                f"### {reason}",
                "",
            ])

            for path in paths:
                report.append(
                    f"- {path.relative_to(ROOT).as_posix()}"
                )

            report.append("")

    report.extend([
        "## Notes",
        "",
        "- Only files with exactly the standard field set are eligible.",
        "- Invalid or ambiguous front matter is skipped.",
        "- Original field text and Markdown body are preserved.",
        "- No files are modified in preview-only mode.",
        "",
    ])

    REPORT_FILE.write_text(
        "\n".join(report),
        encoding="utf-8",
    )

    print("Front matter field-order operation complete.")
    print(f"Mode: {mode_name}")
    print(f"Markdown files scanned: {len(markdown_files)}")
    print(f"Files already in standard order: {already_standard}")
    print(f"Files eligible for reordering: {len(eligible)}")
    print(f"Files modified: {len(changed_paths)}")
    print(f"Files skipped: {sum(len(paths) for paths in skipped.values())}")
    print(f"Report: {REPORT_FILE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
