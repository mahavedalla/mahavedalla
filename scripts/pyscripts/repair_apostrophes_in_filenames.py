
from pathlib import Path
from datetime import datetime
import argparse
import hashlib
import shutil
import sys


ROOT = Path(__file__).resolve().parents[2]
QUESTIONS_DIR = ROOT / "questions"
BACKUP_DIR = ROOT / "backups"
REPORT_DIR = ROOT / "scripts" / "md"
REPORT_FILE = REPORT_DIR / "apostrophe_filename_repair_report.md"

APOSTROPHES = ("'", "’")


def sha256_file(path):
    """Calculate a file's SHA-256 hash."""
    digest = hashlib.sha256()

    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)

    return digest.hexdigest()


def create_verified_backup():
    """Create and verify a complete backup of questions/."""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup_path = BACKUP_DIR / f"questions_backup_{timestamp}"
    backup_questions = backup_path / "questions"

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)

    print("Creating backup of the entire questions folder...")

    shutil.copytree(QUESTIONS_DIR, backup_questions)

    original_files = sorted(
        path.relative_to(QUESTIONS_DIR)
        for path in QUESTIONS_DIR.rglob("*")
        if path.is_file()
    )

    backup_files = sorted(
        path.relative_to(backup_questions)
        for path in backup_questions.rglob("*")
        if path.is_file()
    )

    if original_files != backup_files:
        raise RuntimeError("Backup verification failed: file lists differ.")

    for relative_path in original_files:
        original = QUESTIONS_DIR / relative_path
        backup = backup_questions / relative_path

        if sha256_file(original) != sha256_file(backup):
            raise RuntimeError(
                f"Backup verification failed: {relative_path}"
            )

    print("Backup successfully verified.")
    print(f"Backup location: {backup_path.relative_to(ROOT)}")

    return backup_path


def find_candidates():
    """Find Markdown filenames containing straight or curly apostrophes."""
    candidates = []

    for path in sorted(QUESTIONS_DIR.rglob("*.md")):
        actual_filename = path.name

        if not any(mark in actual_filename for mark in APOSTROPHES):
            continue

        expected_filename = actual_filename

        for mark in APOSTROPHES:
            expected_filename = expected_filename.replace(mark, "")

        target_path = path.with_name(expected_filename)

        candidates.append({
            "path": path,
            "relative_path": path.relative_to(ROOT),
            "actual_filename": actual_filename,
            "expected_filename": expected_filename,
            "target_path": target_path,
            "status": None,
        })

    return candidates


def classify_candidates(candidates):
    """Identify filename collisions before any renaming."""
    target_counts = {}

    for item in candidates:
        target = item["target_path"]
        target_key = str(target).casefold()
        target_counts[target_key] = target_counts.get(target_key, 0) + 1

    for item in candidates:
        target = item["target_path"]
        source = item["path"]

        if target_counts[str(target).casefold()] > 1:
            item["status"] = "SKIP - multiple files share target filename"

        elif target.exists() and target != source:
            item["status"] = "SKIP - target filename already exists"

        else:
            item["status"] = "ELIGIBLE - apostrophe can be removed"


def apply_renames(candidates, sample_size=None, apply_all=False):
    """Apply selected safe renames."""
    eligible = [
        item for item in candidates
        if item["status"] == "ELIGIBLE - apostrophe can be removed"
    ]

    if sample_size is not None:
        selected = eligible[:sample_size]
    elif apply_all:
        selected = eligible
    else:
        selected = []

    selected_ids = {id(item) for item in selected}

    for item in eligible:
        if id(item) not in selected_ids:
            if sample_size is not None:
                item["status"] = "NOT APPLIED - outside sample"
            else:
                item["status"] = "ELIGIBLE - preview only"

    for item in selected:
        source = item["path"]
        target = item["target_path"]

        # Recheck immediately before renaming.
        if target.exists():
            item["status"] = "SKIP - target appeared before renaming"
            continue

        try:
            source.rename(target)
            item["status"] = "RENAMED - apostrophe removed"
            item["new_path"] = target.relative_to(ROOT)

        except OSError as error:
            item["status"] = f"ERROR - {error}"

    return len(selected)


def write_report(candidates, total_files, mode, backup_path=None):
    """Write the Markdown report."""
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    counts = {}

    for item in candidates:
        status = item["status"]
        counts[status] = counts.get(status, 0) + 1

    report = [
        "# Apostrophe Filename Repair Report",
        "",
        "This report identifies Markdown filenames containing apostrophes "
        "and records the results of the filename repair.",
        "",
        "**Only filenames are changed. YAML front matter, Markdown headings, "
        "and file contents are not modified.**",
        "",
        "**Straight apostrophes (') and curly apostrophes (’) are targeted.**",
        "",
        f"Run date: {datetime.now().strftime('%m-%d-%Y %H:%M:%S')}",
        f"Run mode: {mode}",
        "",
        "## Summary",
        "",
        f"- Markdown files scanned: {total_files}",
        f"- Files containing apostrophes in their filenames: {len(candidates)}",
    ]

    for status, count in sorted(counts.items()):
        report.append(f"- {status}: {count}")

    if backup_path:
        report.extend([
            "",
            f"- Verified backup: `{backup_path.relative_to(ROOT).as_posix()}`",
        ])

    report.extend([
        "",
        "## File-by-File Results",
        "",
    ])

    if candidates:
        for item in candidates:
            report.extend([
                f"### `{item['relative_path'].as_posix()}`",
                "",
                f"- Actual filename: `{item['actual_filename']}`",
                f"- Proposed filename: `{item['expected_filename']}`",
                f"- Status: **{item['status']}**",
            ])

            if item.get("new_path"):
                report.append(
                    f"- New file path: `{item['new_path'].as_posix()}`"
                )

            report.append("")
    else:
        report.extend([
            "No Markdown filenames containing apostrophes were found.",
            "",
        ])

    REPORT_FILE.write_text(
        "\n".join(report),
        encoding="utf-8"
    )


def main():
    parser = argparse.ArgumentParser(
        description="Remove apostrophes from Markdown filenames."
    )

    parser.add_argument(
        "--apply-sample",
        type=int,
        metavar="N",
        help="Apply renames to the first N eligible files."
    )

    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply all eligible renames."
    )

    args = parser.parse_args()

    if args.apply and args.apply_sample is not None:
        parser.error("Use either --apply or --apply-sample, not both.")

    if args.apply_sample is not None and args.apply_sample < 1:
        parser.error("--apply-sample must be at least 1.")

    if not QUESTIONS_DIR.is_dir():
        raise SystemExit(
            f"Questions directory not found: {QUESTIONS_DIR}"
        )

    markdown_files = sorted(QUESTIONS_DIR.rglob("*.md"))
    total_files = len(markdown_files)

    candidates = find_candidates()
    classify_candidates(candidates)

    applying = args.apply or args.apply_sample is not None
    backup_path = None

    eligible_count = sum(
        item["status"] == "ELIGIBLE - apostrophe can be removed"
        for item in candidates
    )

    if applying and eligible_count:
        try:
            backup_path = create_verified_backup()
        except Exception as error:
            raise SystemExit(
                f"ABORTED: No files were renamed. Backup failed: {error}"
            )

    if args.apply:
        mode = "GLOBAL APPLICATION"
        apply_renames(candidates, apply_all=True)

    elif args.apply_sample is not None:
        mode = f"SAMPLE APPLICATION ({args.apply_sample})"
        apply_renames(candidates, sample_size=args.apply_sample)

    else:
        mode = "READ-ONLY PREVIEW"
        apply_renames(candidates)

    write_report(
        candidates,
        total_files,
        mode,
        backup_path
    )

    renamed = sum(
        item["status"] == "RENAMED - apostrophe removed"
        for item in candidates
    )

    print()
    print("Apostrophe filename repair complete.")
    print(f"Markdown files scanned: {total_files}")
    print(f"Files containing apostrophes: {len(candidates)}")
    print(f"Eligible before application: {eligible_count}")
    print(f"Files renamed: {renamed}")
    print(f"Report: {REPORT_FILE.relative_to(ROOT)}")

    if backup_path:
        print(f"Verified backup: {backup_path.relative_to(ROOT)}")

    if not applying:
        print("Read-only preview: no files were modified.")


if __name__ == "__main__":
    main()
