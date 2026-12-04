#!/usr/bin/env python3
"""
Repair front-matter field ordering across Mahavedalla question files.

Scans:
    questions/**/*.md

Report:
    scripts/md/nonstandard_front_matter_fields_repair_report.md

Modes:
    Preview (default): report proposed changes; modify nothing.
    --apply-sample N: repair at most N eligible files.
    --apply: repair all eligible files.

Safety:
    - Only files containing exactly the standard fields are eligible.
    - Missing, unexpected, malformed, or otherwise unrecognized front matter
      is reported for manual review and left unchanged.
    - Before either apply mode, a timestamped backup of the entire questions
      directory is created and verified.
    - No files are modified unless the backup verification succeeds.
"""

import argparse
import hashlib
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

try:
    import yaml
except ImportError:
    sys.exit(
        "Missing dependency: PyYAML\n"
        "Install it with: python3 -m pip install PyYAML"
    )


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

# Matches a top-level YAML key line. Standard fields are all simple string keys.
TOP_LEVEL_KEY_RE = re.compile(r"^([A-Za-z][A-Za-z0-9 _-]*):(?:[ \t].*)?$")


def read_front_matter(path):
    """Return file lines, front-matter boundaries, metadata, and status."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        return None, None, None, f"Read error: {exc}"

    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return None, None, None, "Missing opening delimiter"

    closing_index = next(
        (
            i for i, line in enumerate(lines[1:], start=1)
            if line.strip() == "---"
        ),
        None,
    )
    if closing_index is None:
        return None, None, None, "Missing closing delimiter"

    raw = "".join(lines[1:closing_index])
    try:
        metadata = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        message = str(exc).splitlines()[0]
        return None, None, None, f"Invalid YAML: {message}"

    if metadata is None:
        return None, None, None, "Empty front matter"
    if not isinstance(metadata, dict):
        return None, None, None, "Front matter is not a key-value mapping"

    return lines, closing_index, metadata, "OK"


def split_field_blocks(front_lines):
    """
    Split raw front matter into top-level key blocks without reserializing YAML.
    Returns (preamble, blocks, status). Each block retains its original text.
    """
    key_positions = []
    for index, line in enumerate(front_lines):
        content = line.rstrip("\r\n")
        match = TOP_LEVEL_KEY_RE.match(content)
        if match:
            key_positions.append((index, match.group(1)))

    if not key_positions:
        return None, None, "Could not identify top-level metadata fields"

    preamble = front_lines[:key_positions[0][0]]
    blocks = {}
    for pos, (start, key) in enumerate(key_positions):
        end = (
            key_positions[pos + 1][0]
            if pos + 1 < len(key_positions)
            else len(front_lines)
        )
        if key in blocks:
            return None, None, f"Duplicate field: {key}"
        blocks[key] = front_lines[start:end]

    # Non-comment, nonblank preamble may indicate syntax the script should not
    # move around automatically. Preserve comments/blank lines as a preamble.
    if any(line.strip() and not line.lstrip().startswith("#") for line in preamble):
        return None, None, "Unrecognized content before the first metadata field"

    return preamble, blocks, "OK"


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def snapshot_tree(directory):
    """Return relative-path -> (size, SHA-256) for all files in a tree."""
    snapshot = {}
    for path in sorted(p for p in directory.rglob("*") if p.is_file()):
        rel = path.relative_to(directory).as_posix()
        snapshot[rel] = (path.stat().st_size, sha256_file(path))
    return snapshot


def create_verified_backup(root, questions_dir):
    backup_root = root / "backups"
    backup_root.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = backup_root / f"questions_backup_{timestamp}"
    suffix = 1
    while backup_dir.exists():
        backup_dir = backup_root / f"questions_backup_{timestamp}_{suffix}"
        suffix += 1

    shutil.copytree(questions_dir, backup_dir)

    original = snapshot_tree(questions_dir)
    copied = snapshot_tree(backup_dir)
    if original != copied:
        shutil.rmtree(backup_dir, ignore_errors=True)
        raise RuntimeError(
            "Backup verification failed. No question files were modified."
        )

    return backup_dir


def inspect_file(path):
    lines, closing_index, metadata, status = read_front_matter(path)
    if status != "OK":
        return {"status": status}

    actual_fields = [str(key) for key in metadata.keys()]
    missing = [field for field in STANDARD_FIELDS if field not in actual_fields]
    unexpected = [field for field in actual_fields if field not in STANDARD_FIELDS]

    if missing or unexpected:
        details = []
        if missing:
            details.append("missing: " + ", ".join(missing))
        if unexpected:
            details.append("unexpected: " + ", ".join(unexpected))
        return {"status": "Manual review (" + "; ".join(details) + ")"}

    preamble, blocks, block_status = split_field_blocks(lines[1:closing_index])
    if block_status != "OK":
        return {"status": "Manual review (" + block_status + ")"}

    if set(blocks) != set(STANDARD_FIELDS) or len(blocks) != len(STANDARD_FIELDS):
        return {"status": "Manual review (raw field blocks do not match parsed fields)"}

    if actual_fields == STANDARD_FIELDS:
        return {"status": "Already standard"}

    new_front_matter = preamble + [
        line
        for field in STANDARD_FIELDS
        for line in blocks[field]
    ]
    new_lines = lines[:1] + new_front_matter + lines[closing_index:]
    return {
        "status": "Eligible",
        "old_order": actual_fields,
        "new_lines": new_lines,
    }


def write_report(output_path, total, already_standard, eligible, repaired, skipped, mode, backup):
    report = [
        "# Front Matter Field Order Repair",
        "",
        "This report records the field-order audit and repair results.",
        "Only files with exactly the standard fields are eligible for automatic reordering.",
        "",
        "## Summary",
        "",
        f"- Mode: {mode}",
        f"- Markdown files scanned: {total}",
        f"- Already in standard order: {already_standard}",
        f"- Eligible for reordering: {eligible}",
        f"- Files repaired in this run: {repaired}",
        f"- Files skipped for manual review: {len(skipped)}",
        f"- Backup: `{backup}`" if backup else "- Backup: Not created (preview mode or no changes applied)",
        "",
        "## Files Repaired or Eligible",
        "",
    ]

    if not eligible:
        report.append("No files require field reordering.")
        report.append("")
    else:
        for item in eligible:
            report.append(f"### `{item['path']}`")
            report.append("")
            report.append(f"- Status: {item['result']}")
            report.append("- Original order: " + ", ".join(f"`{x}`" for x in item["old_order"]))
            report.append("- Standard order: " + ", ".join(f"`{x}`" for x in STANDARD_FIELDS))
            report.append("")

    report.extend(["## Files Requiring Manual Review", ""])
    if not skipped:
        report.append("None.")
    else:
        for item in skipped:
            report.append(f"- `{item['path']}` — {item['status']}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(report) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(
        description="Repair nonstandard ordering of standard question front-matter fields."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--apply-sample",
        type=int,
        metavar="N",
        help="Repair at most N eligible files after creating a verified backup.",
    )
    mode.add_argument(
        "--apply",
        action="store_true",
        help="Repair all eligible files after creating a verified backup.",
    )
    args = parser.parse_args()

    if args.apply_sample is not None and args.apply_sample < 1:
        parser.error("--apply-sample must be at least 1")

    root = Path(__file__).resolve().parents[2]
    questions_dir = root / "questions"
    output_path = root / "scripts" / "md" / "nonstandard_front_matter_fields_repair_report.md"

    if not questions_dir.is_dir():
        sys.exit(f"Error: questions directory not found: {questions_dir}")

    files = sorted(
        (
            path for path in questions_dir.rglob("*")
            if path.is_file() and path.suffix.lower() == ".md"
        ),
        key=lambda path: path.as_posix().casefold(),
    )

    eligible_all = []
    skipped = []
    already_standard = 0

    for path in files:
        relative_path = path.relative_to(root).as_posix()
        result = inspect_file(path)
        if result["status"] == "Already standard":
            already_standard += 1
        elif result["status"] == "Eligible":
            eligible_all.append({
                "path": relative_path,
                "file_path": path,
                "old_order": result["old_order"],
                "new_lines": result["new_lines"],
            })
        else:
            skipped.append({"path": relative_path, "status": result["status"]})

    if args.apply:
        mode_name = "Full apply"
        selected = eligible_all
    elif args.apply_sample is not None:
        mode_name = f"Sample apply (maximum {args.apply_sample})"
        selected = eligible_all[:args.apply_sample]
    else:
        mode_name = "Preview"
        selected = []

    backup_path = None
    repaired = 0

    if selected:
        try:
            backup_path = create_verified_backup(root, questions_dir)
        except Exception as exc:
            sys.exit(f"ERROR: {exc}")

        for item in selected:
            try:
                item["file_path"].write_text(
                    "".join(item["new_lines"]),
                    encoding="utf-8",
                    newline="",
                )
            except OSError as exc:
                sys.exit(
                    f"ERROR writing {item['path']}: {exc}\n"
                    f"A verified backup is available at: {backup_path}"
                )
            item["result"] = "Repaired"
            repaired += 1

    eligible_report = []
    selected_paths = {item["path"] for item in selected}
    for item in eligible_all:
        eligible_report.append({
            "path": item["path"],
            "old_order": item["old_order"],
            "result": "Repaired" if item["path"] in selected_paths else "Would repair",
        })

    write_report(
        output_path,
        len(files),
        already_standard,
        eligible_report,
        repaired,
        skipped,
        mode_name,
        backup_path,
    )

    print(f"Mode: {mode_name}")
    print(f"Markdown files scanned: {len(files)}")
    print(f"Already in standard order: {already_standard}")
    print(f"Eligible for reordering: {len(eligible_all)}")
    print(f"Files repaired in this run: {repaired}")
    print(f"Files requiring manual review: {len(skipped)}")
    if backup_path:
        print(f"Verified backup: {backup_path}")
    print(f"Report written to: {output_path}")


if __name__ == "__main__":
    main()
