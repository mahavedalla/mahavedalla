
#!/usr/bin/env python3
"""
Repair empty Notes sections in Mahavedalla question files.

Canonical empty Notes section:
    <!-- Notes: -->

Canonical populated Notes section:
    <!--

    Notes:

    ...content...

    -->

The script converts recognized empty multiline Notes sections to the
single-line form. Populated Notes sections are preserved.

Scans:
    questions/**/*.md

Report:
    scripts/md/empty_notes_sections_repair_report.md

Modes:
    Preview (default): report proposed changes; modify nothing.
    --apply-sample N: repair at most N eligible files.
    --apply: repair all eligible files.

Safety:
    - Only clearly empty Notes sections are automatically repaired.
    - Populated Notes sections are never modified.
    - Missing or ambiguous Notes sections are not automatically repaired.
    - Before either apply mode, a timestamped backup of the entire
      questions directory is created and verified.
    - No question files are modified unless backup verification succeeds.
"""

import argparse
import hashlib
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path


STANDARD_EMPTY = "<!-- Notes: -->"

COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)


def read_file(path):
    """Read a Markdown file."""

    try:
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        return None, str(exc)


def find_front_matter_end(text):
    """Return the character position immediately after closing YAML."""

    lines = text.splitlines(keepends=True)

    if not lines or lines[0].strip() != "---":
        return None

    position = len(lines[0])

    for line in lines[1:]:
        position += len(line)

        if line.strip() == "---":
            return position

    return None


def inspect_file(path):
    """Determine whether an empty Notes section can be safely repaired."""

    result = read_file(path)

    if isinstance(result, tuple):
        return {"status": f"Read error: {result[1]}"}

    text = result
    body_start = find_front_matter_end(text)

    if body_start is None:
        return {
            "status": "Manual review (missing or malformed front matter)"
        }

    body = text[body_start:]

    matches = list(COMMENT_RE.finditer(body))

    notes_comments = []

    for match in matches:
        content = match.group()[4:-3]
        lines = content.splitlines()

        label_positions = [
            index
            for index, line in enumerate(lines)
            if line.strip() == "Notes:"
        ]

        if label_positions:
            notes_comments.append((match, lines, label_positions))

    # Look for an unclosed comment containing a Notes label.
    unmatched_openers = body.count("<!--") - len(matches)

    if unmatched_openers > 0:
        last_opener = body.rfind("<!--")
        unfinished = body[last_opener:]

        if "Notes:" in unfinished:
            return {
                "status": (
                    "Manual review (Notes comment has no closing marker)"
                )
            }

    if not notes_comments:
        return {
            "status": "No Notes section found (not eligible)"
        }

    if len(notes_comments) > 1:
        return {
            "status": (
                "Manual review (multiple comments contain a Notes label)"
            )
        }

    match, lines, label_positions = notes_comments[0]

    if len(label_positions) != 1:
        return {
            "status": (
                "Manual review (multiple Notes labels in one comment)"
            )
        }

    label_index = label_positions[0]

    # Content before the Notes label makes the structure ambiguous.
    if any(line.strip() for line in lines[:label_index]):
        return {
            "status": (
                "Manual review (content precedes the Notes label)"
            )
        }

    # Anything substantive after Notes: means the section is populated.
    content_after_label = lines[label_index + 1:]

    if any(line.strip() for line in content_after_label):
        return {
            "status": "Populated Notes section (preserved)"
        }

    original_comment = match.group()

    if original_comment == STANDARD_EMPTY:
        return {
            "status": "Already in standard empty format"
        }

    new_text = (
        text[:body_start + match.start()]
        + STANDARD_EMPTY
        + text[body_start + match.end():]
    )

    return {
        "status": "Eligible",
        "original": original_comment,
        "replacement": STANDARD_EMPTY,
        "new_text": new_text,
    }


def sha256_file(path):
    """Calculate a file's SHA-256 hash."""

    digest = hashlib.sha256()

    with path.open("rb") as handle:
        for chunk in iter(
            lambda: handle.read(1024 * 1024),
            b"",
        ):
            digest.update(chunk)

    return digest.hexdigest()


def snapshot_tree(directory):
    """Return relative path, size, and hash for every file."""

    snapshot = {}

    for path in sorted(
        item for item in directory.rglob("*") if item.is_file()
    ):
        relative = path.relative_to(directory).as_posix()

        snapshot[relative] = (
            path.stat().st_size,
            sha256_file(path),
        )

    return snapshot


def create_verified_backup(root, questions_dir):
    """Create and verify a timestamped backup of questions/."""

    backup_root = root / "backups"
    backup_root.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    backup_dir = backup_root / f"questions_backup_{timestamp}"
    suffix = 1

    while backup_dir.exists():
        backup_dir = (
            backup_root
            / f"questions_backup_{timestamp}_{suffix}"
        )
        suffix += 1

    shutil.copytree(questions_dir, backup_dir)

    original = snapshot_tree(questions_dir)
    copied = snapshot_tree(backup_dir)

    if original != copied:
        shutil.rmtree(backup_dir, ignore_errors=True)

        raise RuntimeError(
            "Backup verification failed. "
            "No question files were modified."
        )

    return backup_dir


def write_report(
    output_path,
    records,
    total,
    repaired,
    mode,
    backup,
):
    """Write the Markdown repair report."""

    counts = {
        "Eligible": 0,
        "Already in standard empty format": 0,
        "Populated Notes section (preserved)": 0,
        "No Notes section found (not eligible)": 0,
        "Manual review": 0,
        "Read error": 0,
    }

    for item in records:
        status = item["status"]

        if status.startswith("Manual review"):
            counts["Manual review"] += 1
        elif status.startswith("Read error"):
            counts["Read error"] += 1
        elif status in counts:
            counts[status] += 1

    report = [
        "# Empty Notes Sections — Repair Report",
        "",
        "## Purpose and Formatting Convention",
        "",
        "This report documents the inspection and repair of empty Notes sections.",
        "",
        "The repository uses two Notes formats:",
        "",
        "**Empty Notes section:**",
        "",
        "```markdown",
        "<!-- Notes: -->",
        "```",
        "",
        "**Populated Notes section:**",
        "",
        "```markdown",
        "<!--",
        "",
        "Notes:",
        "",
        "...content...",
        "",
        "-->",
        "```",
        "",
        "The compact single-line format is used when Notes contains no content.",
        "The multiline format is retained when Notes contains substantive content,",
        "for visual clarity and ease of editing.",
        "",
        "This script automatically changes only clearly empty multiline Notes",
        "sections. It does not create missing Notes sections, modify populated",
        "sections, or guess how to repair ambiguous comment structures.",
        "",
        "## Summary",
        "",
        f"- Mode: {mode}",
        f"- Markdown files inspected: {total}",
        f"- Eligible for repair: {counts['Eligible']}",
        f"- Files repaired in this run: {repaired}",
        f"- Already in standard empty format: {counts['Already in standard empty format']}",
        f"- Populated Notes sections preserved: {counts['Populated Notes section (preserved)']}",
        f"- No Notes section found: {counts['No Notes section found (not eligible)']}",
        f"- Files requiring manual review: {counts['Manual review']}",
        f"- Read errors: {counts['Read error']}",
        (
            f"- Verified backup: `{backup}`"
            if backup
            else "- Backup: Not created (preview mode or no repairs applied)"
        ),
        "",
        "## Files Repaired or Eligible",
        "",
    ]

    eligible = [
        item for item in records
        if item["status"] == "Eligible"
    ]

    if not eligible:
        report.extend(["No eligible files found.", ""])

    for item in eligible:
        report.append(f"### `{item['path']}`")
        report.append("")
        report.append(
            "- Result: "
            + (
                "Repaired"
                if item.get("repaired")
                else "Would repair"
            )
        )
        report.append("")
        report.append("Original Notes section:")
        report.append("")
        report.append("```markdown")
        report.append(item["original"])
        report.append("```")
        report.append("")
        report.append("Replacement:")
        report.append("")
        report.append("```markdown")
        report.append(item["replacement"])
        report.append("```")
        report.append("")

    report.extend([
        "## Populated Notes Sections Preserved",
        "",
    ])

    populated = [
        item for item in records
        if item["status"] == "Populated Notes section (preserved)"
    ]

    if populated:
        for item in populated:
            report.append(f"- `{item['path']}`")
    else:
        report.append("None.")

    report.extend([
        "",
        "## Files Already in Standard Empty Format",
        "",
    ])

    standard = [
        item for item in records
        if item["status"] == "Already in standard empty format"
    ]

    if standard:
        for item in standard:
            report.append(f"- `{item['path']}`")
    else:
        report.append("None.")

    report.extend([
        "",
        "## Files Without a Notes Section",
        "",
    ])

    missing = [
        item for item in records
        if item["status"] == "No Notes section found (not eligible)"
    ]

    if missing:
        for item in missing:
            report.append(f"- `{item['path']}`")
    else:
        report.append("None.")

    report.extend([
        "",
        "## Files Requiring Manual Review",
        "",
    ])

    manual = [
        item for item in records
        if item["status"].startswith("Manual review")
        or item["status"].startswith("Read error")
    ]

    if manual:
        for item in manual:
            report.append(
                f"- `{item['path']}` — {item['status']}"
            )
    else:
        report.append("None.")

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    output_path.write_text(
        "\n".join(report) + "\n",
        encoding="utf-8",
    )


def main():

    parser = argparse.ArgumentParser(
        description=(
            "Standardize clearly empty Notes sections "
            "in Mahavedalla question files."
        )
    )

    modes = parser.add_mutually_exclusive_group()

    modes.add_argument(
        "--apply-sample",
        type=int,
        metavar="N",
        help="Repair at most N eligible files after backup verification.",
    )

    modes.add_argument(
        "--apply",
        action="store_true",
        help="Repair all eligible files after backup verification.",
    )

    args = parser.parse_args()

    if args.apply_sample is not None and args.apply_sample < 1:
        parser.error("--apply-sample must be at least 1")

    root = Path(__file__).resolve().parents[2]
    questions_dir = root / "questions"

    output_path = (
        root
        / "scripts"
        / "md"
        / "empty_notes_sections_repair_report.md"
    )

    if not questions_dir.is_dir():
        sys.exit(
            f"Error: questions directory not found: {questions_dir}"
        )

    files = sorted(
        (
            path
            for path in questions_dir.rglob("*")
            if path.is_file()
            and path.suffix.lower() == ".md"
        ),
        key=lambda path: path.as_posix().casefold(),
    )

    records = []

    for path in files:
        result = inspect_file(path)

        records.append({
            "path": path.relative_to(root).as_posix(),
            "file_path": path,
            **result,
        })

    eligible = [
        item for item in records
        if item["status"] == "Eligible"
    ]

    if args.apply:
        mode_name = "Full apply"
        selected = eligible

    elif args.apply_sample is not None:
        mode_name = f"Sample apply (maximum {args.apply_sample})"
        selected = eligible[:args.apply_sample]

    else:
        mode_name = "Preview"
        selected = []

    backup_path = None
    repaired = 0

    if selected:

        try:
            backup_path = create_verified_backup(
                root,
                questions_dir,
            )

        except Exception as exc:
            sys.exit(f"ERROR: {exc}")

        for item in selected:

            try:
                item["file_path"].write_text(
                    item["new_text"],
                    encoding="utf-8",
                    newline="",
                )

            except OSError as exc:
                sys.exit(
                    f"ERROR writing {item['path']}: {exc}\n"
                    f"Verified backup: {backup_path}"
                )

            item["repaired"] = True
            repaired += 1

    write_report(
        output_path,
        records,
        len(files),
        repaired,
        mode_name,
        backup_path,
    )

    print(f"Mode: {mode_name}")
    print(f"Markdown files inspected: {len(files)}")
    print(f"Eligible for repair: {len(eligible)}")
    print(f"Files repaired in this run: {repaired}")

    if backup_path:
        print(f"Verified backup: {backup_path}")

    print(f"Report written to: {output_path}")


if __name__ == "__main__":
    main()
