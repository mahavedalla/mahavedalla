
#!/usr/bin/env python3
"""
Repair missing standard front-matter fields and field ordering.

Scans:
    questions/**/*.md

Report:
    scripts/md/nonstandard_front_matter_fields_repair_report.md

Modes:
    Preview (default): report proposed changes; modify nothing.
    --apply-sample N: repair at most N eligible files.
    --apply: repair all eligible files.

Insertion defaults:
    Question, Category, Tags, Sutta References, Level, Priority, Number:
        blank
    Date Entered:
        earliest Git-added commit author date, if available; otherwise today
    Last Revised:
        today
    Review Status:
        Not started
    Draft:
        true

Safety:
    - Unexpected fields and malformed or unrecognized front matter are
      reported for manual review and left unchanged.
    - Existing metadata values and raw field text are preserved.
    - Before either apply mode, a timestamped backup of the entire questions
      directory is created and verified.
    - No question files are modified unless backup verification succeeds.
"""

import argparse
import hashlib
import re
import shutil
import subprocess
import sys
from datetime import date, datetime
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

TOP_LEVEL_KEY_RE = re.compile(
    r"^([A-Za-z][A-Za-z0-9 _-]*):(?:[ \t].*)?$"
)

DEFAULT_VALUES = {
    "Question": "",
    "Category": "",
    "Tags": "",
    "Sutta References": "",
    "Date Entered": None,
    "Last Revised": None,
    "Review Status": "Not started",
    "Level": "",
    "Priority": "",
    "Number": "",
    "Draft": "true",
}


def read_front_matter(path):
    """Return file lines, front-matter boundary, metadata, and status."""

    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        return None, None, None, f"Read error: {exc}"

    lines = text.splitlines(keepends=True)

    if not lines or lines[0].strip() != "---":
        return None, None, None, "Missing opening delimiter"

    closing_index = next(
        (
            i
            for i, line in enumerate(lines[1:], start=1)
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
        return None, None, None, (
            "Front matter is not a key-value mapping"
        )

    if not all(isinstance(key, str) for key in metadata):
        return None, None, None, (
            "Front matter contains a non-string metadata key"
        )

    return lines, closing_index, metadata, "OK"


def split_field_blocks(front_lines):
    """
    Split raw front matter into top-level field blocks.

    Each block retains its original text, avoiding YAML reserialization.
    Returns (preamble, blocks, status).
    """

    key_positions = []

    for index, line in enumerate(front_lines):
        content = line.rstrip("\r\n")
        match = TOP_LEVEL_KEY_RE.match(content)

        if match:
            key_positions.append((index, match.group(1)))

    if not key_positions:
        return (
            None,
            None,
            "Could not identify top-level metadata fields",
        )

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

    if any(
        line.strip() and not line.lstrip().startswith("#")
        for line in preamble
    ):
        return (
            None,
            None,
            "Unrecognized content before the first metadata field",
        )

    return preamble, blocks, "OK"


def git_introduction_date(root, relative_path):
    """
    Return (date, provenance) for the earliest Git-added commit.

    Uses the commit author date and follows renames where Git can identify
    them. Returns None for the date when usable history is unavailable.
    """

    try:
        result = subprocess.run(
            [
                "git",
                "log",
                "--follow",
                "--diff-filter=A",
                "--format=%aI",
                "--reverse",
                "--",
                relative_path,
            ],
            cwd=root,
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )

    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"Git lookup unavailable ({exc})"

    if result.returncode != 0:
        detail = result.stderr.strip().splitlines()
        reason = detail[0] if detail else "Git command failed"

        return None, f"Git lookup unavailable ({reason})"

    dates = [
        line.strip()
        for line in result.stdout.splitlines()
        if line.strip()
    ]

    if not dates:
        return None, "No Git-added commit found"

    try:
        recorded_date = datetime.fromisoformat(
            dates[0].replace("Z", "+00:00")
        )

    except ValueError:
        return None, f"Unrecognized Git date: {dates[0]}"

    return (
        recorded_date.strftime("%m-%d-%Y"),
        "Git earliest added-commit author date",
    )


def sha256_file(path):
    digest = hashlib.sha256()

    with path.open("rb") as handle:
        for chunk in iter(
            lambda: handle.read(1024 * 1024),
            b"",
        ):
            digest.update(chunk)

    return digest.hexdigest()


def snapshot_tree(directory):
    """Return relative-path -> (size, SHA-256) for every file."""

    snapshot = {}

    for path in sorted(
        p for p in directory.rglob("*") if p.is_file()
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


def inspect_file(path, root, today):
    """Determine whether a file needs reordering or missing fields inserted."""

    lines, closing_index, metadata, status = read_front_matter(path)

    if status != "OK":
        return {"status": status}

    actual_fields = list(metadata.keys())

    missing = [
        field
        for field in STANDARD_FIELDS
        if field not in actual_fields
    ]

    unexpected = [
        field
        for field in actual_fields
        if field not in STANDARD_FIELDS
    ]

    # Do not automatically repair files containing unexpected fields.
    if unexpected:
        details = (
            "unexpected fields: " + ", ".join(unexpected)
        )

        if missing:
            details += (
                "; missing fields: " + ", ".join(missing)
            )

        return {
            "status": "Manual review (" + details + ")"
        }

    preamble, blocks, block_status = split_field_blocks(
        lines[1:closing_index]
    )

    if block_status != "OK":
        return {
            "status": "Manual review (" + block_status + ")"
        }

    if (
        len(blocks) != len(actual_fields)
        or set(blocks) != set(actual_fields)
    ):
        return {
            "status": (
                "Manual review "
                "(raw field blocks do not match parsed fields)"
            )
        }

    additions = {}
    date_sources = {}

    for field in missing:

        if field == "Date Entered":
            git_date, source = git_introduction_date(
                root,
                path.relative_to(root).as_posix(),
            )

            additions[field] = git_date or today

            if git_date:
                date_sources[field] = source
            else:
                date_sources[field] = (
                    f"Today's date fallback ({source})"
                )

        elif field == "Last Revised":
            additions[field] = today
            date_sources[field] = "Today's date"

        else:
            additions[field] = DEFAULT_VALUES[field]

    # Construct the new front matter in the standard order.
    new_front_matter = list(preamble)

    for field in STANDARD_FIELDS:

        if field in blocks:
            new_front_matter.extend(blocks[field])

        elif field in additions:
            new_front_matter.append(
                f"{field}:\n"
                if additions[field] == ""
                else f"{field}: {additions[field]}\n"
)

    new_lines = (
        lines[:1]
        + new_front_matter
        + lines[closing_index:]
    )

    existing_order = [
        field
        for field in STANDARD_FIELDS
        if field in actual_fields
    ]

    order_incorrect = actual_fields != existing_order

    if not missing and not order_incorrect:
        return {"status": "Already standard"}

    change_types = []

    if missing:
        change_types.append("missing fields inserted")

    if order_incorrect:
        change_types.append("existing fields reordered")

    return {
        "status": "Eligible",
        "old_order": actual_fields,
        "missing": missing,
        "additions": additions,
        "date_sources": date_sources,
        "new_lines": new_lines,
        "change_types": change_types,
    }


def write_report(
    output_path,
    total,
    already_standard,
    eligible,
    repaired,
    skipped,
    mode,
    backup,
    today,
):
    """Write the Markdown repair report."""

    report = [
        "# Nonstandard Front Matter Fields — Repair Report",
        "",
        "This report records proposed or completed front-matter repairs.",
        "",
        "Missing standard fields are inserted with the documented defaults.",
        "Unexpected fields and malformed front matter are left for manual review.",
        "",
        "## Insertion Defaults",
        "",
        "- `Date Entered`: earliest Git-added commit author date when available; otherwise today's date.",
        "- `Last Revised`: today's date.",
        "- `Review Status`: `Not started`.",
        "- `Draft`: `true`.",
        "- All other missing standard fields: blank.",
        f"- Today's date used for this run: `{today}`.",
        "",
        "## Summary",
        "",
        f"- Mode: {mode}",
        f"- Markdown files scanned: {total}",
        f"- Files already in standard order with all standard fields: {already_standard}",
        f"- Files eligible for repair: {len(eligible)}",
        f"- Files repaired in this run: {repaired}",
        f"- Files requiring manual review: {len(skipped)}",
        (
            f"- Backup: `{backup}`"
            if backup
            else "- Backup: Not created (preview mode or no changes applied)"
        ),
        "",
        "## Files Repaired or Eligible",
        "",
    ]

    if not eligible:
        report.extend([
            "No files require repair.",
            "",
        ])

    else:
        for item in eligible:
            report.append(f"### `{item['path']}`")
            report.append("")

            report.append(f"- Status: {item['result']}")

            report.append(
                "- Original fields: "
                + (
                    ", ".join(
                        f"`{field}`"
                        for field in item["old_order"]
                    )
                    or "(none)"
                )
            )

            if item["missing"]:
                report.append(
                    "- Missing fields inserted: "
                    + ", ".join(
                        f"`{field}`"
                        for field in item["missing"]
                    )
                )

                for field in item["missing"]:

                    if field in item["date_sources"]:
                        report.append(
                            f"  - `{field}`: "
                            f"`{item['additions'][field]}` "
                            f"({item['date_sources'][field]})"
                        )

                    else:
                        value = item["additions"][field]
                        display = value if value else "(blank)"

                        report.append(
                            f"  - `{field}`: `{display}`"
                        )

            if item["change_types"]:
                report.append(
                    "- Changes: "
                    + "; ".join(item["change_types"])
                )

            report.append("")

    report.extend([
        "## Files Requiring Manual Review",
        "",
    ])

    if not skipped:
        report.append("None.")

    else:
        for item in skipped:
            report.append(
                f"- `{item['path']}` — {item['status']}"
            )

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
            "Repair missing and incorrectly ordered "
            "standard question front-matter fields."
        )
    )

    mode = parser.add_mutually_exclusive_group()

    mode.add_argument(
        "--apply-sample",
        type=int,
        metavar="N",
        help=(
            "Repair at most N eligible files "
            "after creating a verified backup."
        ),
    )

    mode.add_argument(
        "--apply",
        action="store_true",
        help=(
            "Repair all eligible files "
            "after creating a verified backup."
        ),
    )

    args = parser.parse_args()

    if (
        args.apply_sample is not None
        and args.apply_sample < 1
    ):
        parser.error("--apply-sample must be at least 1")

    root = Path(__file__).resolve().parents[2]

    questions_dir = root / "questions"

    output_path = (
        root
        / "scripts"
        / "md"
        / "nonstandard_front_matter_fields_repair_report.md"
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

    today = date.today().strftime("%m-%d-%Y")

    eligible_all = []
    skipped = []
    already_standard = 0

    for path in files:

        relative_path = path.relative_to(root).as_posix()

        result = inspect_file(path, root, today)

        if result["status"] == "Already standard":
            already_standard += 1

        elif result["status"] == "Eligible":
            eligible_all.append({
                "path": relative_path,
                "file_path": path,
                "old_order": result["old_order"],
                "missing": result["missing"],
                "additions": result["additions"],
                "date_sources": result["date_sources"],
                "new_lines": result["new_lines"],
                "change_types": result["change_types"],
            })

        else:
            skipped.append({
                "path": relative_path,
                "status": result["status"],
            })

    if args.apply:
        mode_name = "Full apply"
        selected = eligible_all

    elif args.apply_sample is not None:
        mode_name = (
            f"Sample apply (maximum {args.apply_sample})"
        )
        selected = eligible_all[:args.apply_sample]

    else:
        mode_name = "Preview"
        selected = []

    backup_path = None
    repaired = 0

    # A verified full questions/ backup is mandatory before any repairs.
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

    selected_paths = {
        item["path"]
        for item in selected
    }

    eligible_report = []

    for item in eligible_all:
        eligible_report.append({
            **item,
            "result": (
                "Repaired"
                if item["path"] in selected_paths
                else "Would repair"
            ),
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
        today,
    )

    print(f"Mode: {mode_name}")
    print(f"Markdown files scanned: {len(files)}")
    print(f"Already standard: {already_standard}")
    print(f"Eligible for repair: {len(eligible_all)}")
    print(f"Files repaired in this run: {repaired}")
    print(f"Files requiring manual review: {len(skipped)}")

    if backup_path:
        print(f"Verified backup: {backup_path}")

    print(f"Report written to: {output_path}")


if __name__ == "__main__":
    main()
