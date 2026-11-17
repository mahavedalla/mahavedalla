
#!/usr/bin/env python3
"""
Remove unexpected front matter fields whose values are genuinely blank.

Safety:
- Preview only by default.
- --apply-sample N applies changes to the first N eligible files.
- --apply applies changes to all eligible files.
- Preserves the original formatting and order of remaining front matter.
- Does not modify the Markdown body.
- Skips malformed or ambiguous front matter.
- Skips blank fields containing comments, to avoid discarding information.

Report:
scripts/md/blank_unexpected_fields_report.csv
"""

from pathlib import Path
import argparse
import csv
import re
import sys

import yaml


ROOT = Path(__file__).resolve().parents[2]
QUESTIONS_DIR = ROOT / "questions"
REPORT_DIR = ROOT / "scripts" / "md"
REPORT_PATH = REPORT_DIR / "blank_unexpected_fields_report.csv"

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

# Matches ordinary, unindented YAML key lines.
KEY_LINE = re.compile(r"^([^#\s][^:]*):(?:[ \t]*(.*))?$")


def read_text_preserving_newlines(path):
    with path.open("r", encoding="utf-8", newline="") as file:
        return file.read()


def write_text_preserving_newlines(path, content):
    with path.open("w", encoding="utf-8", newline="") as file:
        file.write(content)


def is_blank(value):
    """Return True only for values that are genuinely empty."""
    return (
        value is None
        or value == ""
        or value == []
        or value == {}
        or (isinstance(value, str) and not value.strip())
    )


def parse_front_matter(content):
    """
    Return parsed metadata and the original line boundaries.

    Returns None if the front matter is absent, malformed, or cannot
    be matched safely to its original top-level field lines.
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

    yaml_lines = lines[1:closing_index]
    yaml_text = "".join(yaml_lines)

    try:
        metadata = yaml.safe_load(yaml_text)
    except yaml.YAMLError:
        return None

    if not isinstance(metadata, dict):
        return None

    # Locate top-level key lines in the original YAML.
    key_starts = []
    for index, line in enumerate(yaml_lines):
        match = KEY_LINE.match(line.rstrip("\r\n"))
        if match:
            raw_key = match.group(1).strip()
            try:
                parsed_key = yaml.safe_load(raw_key)
            except yaml.YAMLError:
                return None

            if not isinstance(parsed_key, str):
                return None

            key_starts.append((index, parsed_key))

    # Require an exact match in both keys and order.
    if [key for _, key in key_starts] != list(metadata.keys()):
        return None

    if len(set(key for _, key in key_starts)) != len(key_starts):
        return None

    return {
        "lines": lines,
        "yaml_lines": yaml_lines,
        "closing_index": closing_index,
        "metadata": metadata,
        "key_starts": key_starts,
    }


def block_has_comments(block_lines):
    """
    Conservatively detect comments in a field block.

    If a candidate blank field contains a comment, leave it alone.
    """
    for line in block_lines:
        stripped = line.lstrip()

        if stripped.startswith("#"):
            return True

        # Also treat inline comments as a reason to skip.
        # This is deliberately conservative.
        if "#" in line:
            return True

    return False


def inspect_file(path):
    content = read_text_preserving_newlines(path)
    parsed = parse_front_matter(content)

    if parsed is None:
        return {
            "path": path,
            "status": "SKIPPED: front matter missing, invalid, or ambiguous",
            "fields": [],
            "new_content": None,
        }

    yaml_lines = parsed["yaml_lines"]
    metadata = parsed["metadata"]
    key_starts = parsed["key_starts"]

    removable = []
    skipped_comment_fields = []

    # Each field block runs from its key line to the next top-level key.
    for index, (line_start, key) in enumerate(key_starts):
        if key in STANDARD_FIELDS:
            continue

        value = metadata[key]
        if not is_blank(value):
            continue

        if index + 1 < len(key_starts):
            line_end = key_starts[index + 1][0]
        else:
            line_end = len(yaml_lines)

        block = yaml_lines[line_start:line_end]

        if block_has_comments(block):
            skipped_comment_fields.append(key)
            continue

        removable.append((key, line_start, line_end))

    if not removable and not skipped_comment_fields:
        return {
            "path": path,
            "status": "NO BLANK UNEXPECTED FIELDS",
            "fields": [],
            "new_content": None,
        }

    if not removable:
        return {
            "path": path,
            "status": "SKIPPED: blank field contains comments",
            "fields": skipped_comment_fields,
            "new_content": None,
        }

    # Remove eligible blocks, working from the bottom upward.
    new_yaml_lines = list(yaml_lines)

    for key, start, end in reversed(removable):
        del new_yaml_lines[start:end]

    new_lines = (
        parsed["lines"][:1]
        + new_yaml_lines
        + parsed["lines"][parsed["closing_index"]:]
    )

    return {
        "path": path,
        "status": "ELIGIBLE",
        "fields": [key for key, _, _ in removable],
        "skipped_comment_fields": skipped_comment_fields,
        "new_content": "".join(new_lines),
    }


def collect_files():
    return sorted(
        path
        for path in QUESTIONS_DIR.rglob("*")
        if path.is_file() and path.suffix.lower() == ".md"
    )


def write_report(results):
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    with REPORT_PATH.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow([
            "File Path",
            "Status",
            "Unexpected Fields to Remove",
            "Blank Fields Skipped Because of Comments",
        ])

        for result in results:
            writer.writerow([
                result["path"].relative_to(ROOT).as_posix(),
                result["status"],
                "; ".join(result.get("fields", [])),
                "; ".join(result.get("skipped_comment_fields", [])),
            ])


def main():
    parser = argparse.ArgumentParser(
        description="Remove blank unexpected fields from question front matter."
    )

    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--preview",
        type=int,
        metavar="N",
        help="Preview the first N eligible files. Omit N to preview all.",
        nargs="?",
        const=0,
    )
    mode.add_argument(
        "--apply-sample",
        type=int,
        metavar="N",
        help="Apply changes to the first N eligible files.",
    )
    mode.add_argument(
        "--apply",
        action="store_true",
        help="Apply changes to all eligible files.",
    )

    args = parser.parse_args()

    if args.apply_sample is not None and args.apply_sample < 1:
        parser.error("--apply-sample must be at least 1")

    if args.preview is not None and args.preview < 0:
        parser.error("--preview cannot be negative")

    files = collect_files()
    results = [inspect_file(path) for path in files]

    eligible = [
        result for result in results
        if result["status"] == "ELIGIBLE"
    ]

    # Default behavior is a full preview.
    apply_mode = args.apply or args.apply_sample is not None

    if args.apply:
        selected = eligible
    elif args.apply_sample is not None:
        selected = eligible[:args.apply_sample]
    elif args.preview and args.preview > 0:
        selected = eligible[:args.preview]
    else:
        selected = eligible

    if apply_mode:
        for result in selected:
            write_text_preserving_newlines(
                result["path"],
                result["new_content"],
            )

    write_report(results)

    print()
    print("BLANK UNEXPECTED FRONT MATTER FIELD CLEANUP")
    print("-------------------------------------------")
    print(f"Markdown files scanned: {len(files)}")
    print(f"Files with removable blank fields: {len(eligible)}")
    print(f"Files selected: {len(selected)}")
    print(f"Files changed: {len(selected) if apply_mode else 0}")
    print(f"Report: {REPORT_PATH.relative_to(ROOT)}")

    if not apply_mode:
        print()
        print("PREVIEW ONLY — no files were changed.")
    elif args.apply_sample is not None:
        print()
        print("SAMPLE APPLICATION COMPLETE.")
    else:
        print()
        print("FULL APPLICATION COMPLETE.")

    print()
    print("Selected files and fields:")
    for result in selected:
        relative_path = result["path"].relative_to(ROOT)
        print(f"\n{relative_path}")
        for field in result["fields"]:
            print(f"  - {field}")

    skipped = [
        result for result in results
        if result["status"].startswith("SKIPPED")
    ]

    print()
    print(f"Files skipped for safety reasons: {len(skipped)}")


if __name__ == "__main__":
    main()
