
from pathlib import Path
from datetime import datetime
import argparse
import hashlib
import re
import shutil
import unicodedata


ROOT = Path(__file__).resolve().parents[2]
QUESTIONS_DIR = ROOT / "questions"
REPORT_PATH = ROOT / "scripts" / "md" / "filename_repair_report.md"
BACKUP_DIR = ROOT / "backups"


def sha256_file(path):
    digest = hashlib.sha256()

    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)

    return digest.hexdigest()


def directory_manifest(directory):
    """Return relative file paths and SHA-256 hashes."""
    manifest = {}

    for path in sorted(directory.rglob("*")):
        if path.is_file():
            relative = path.relative_to(directory).as_posix()
            manifest[relative] = sha256_file(path)

    return manifest


def make_backup():
    """Create and verify a complete backup before any renaming."""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup_root = BACKUP_DIR / f"questions_backup_{timestamp}"
    backup_questions = backup_root / "questions"

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)

    if backup_root.exists():
        raise RuntimeError(
            f"Backup destination already exists: {backup_root}"
        )

    shutil.copytree(QUESTIONS_DIR, backup_questions)

    original_manifest = directory_manifest(QUESTIONS_DIR)
    backup_manifest = directory_manifest(backup_questions)

    if original_manifest != backup_manifest:
        shutil.rmtree(backup_root, ignore_errors=True)
        raise RuntimeError(
            "Backup verification failed. No filenames were changed."
        )

    return backup_root


def normalize_filename(filename):
    """
    Normalize filename mechanics only.

    Does not add the 'whether-' prefix or alter wording.
    """
    name = filename

    # Remove repeated Markdown extensions.
    while name.lower().endswith(".md.md"):
        name = name[:-3]

    # Remove the final extension before processing the stem.
    if name.lower().endswith(".md"):
        stem = name[:-3]
    else:
        stem = name

    # Normalize Unicode and remove diacritics.
    stem = unicodedata.normalize("NFKD", stem)
    stem = "".join(
        char for char in stem
        if not unicodedata.combining(char)
    )

    # Remove apostrophes without inserting a hyphen.
    stem = stem.replace("'", "").replace("’", "")

    # Convert to lowercase.
    stem = stem.lower()

    # Convert whitespace and underscores to hyphens.
    stem = re.sub(r"[\s_]+", "-", stem)

    # Remove punctuation and unsupported characters.
    # Existing hyphens are preserved.
    stem = re.sub(r"[^a-z0-9-]", "", stem)

    # Collapse repeated hyphens.
    stem = re.sub(r"-+", "-", stem)

    # Remove leading and trailing hyphens.
    stem = stem.strip("-")

    if not stem:
        return None

    return f"{stem}.md"


def inspect_files():
    """Identify files whose names would change under normalization."""
    plans = []

    markdown_files = sorted(
        path for path in QUESTIONS_DIR.rglob("*")
        if path.is_file() and path.suffix.lower() == ".md"
    )

    for path in markdown_files:
        new_name = normalize_filename(path.name)

        if new_name is None:
            plans.append({
                "path": path,
                "target": None,
                "status": "SKIP - normalized filename would be empty",
            })
            continue

        if new_name == path.name:
            continue

        plans.append({
            "path": path,
            "target": path.with_name(new_name),
            "status": "ELIGIBLE - filename can be normalized",
        })

    return markdown_files, plans


def resolve_collisions(plans):
    """Mark every candidate involved in a target-name collision."""
    target_groups = {}

    for plan in plans:
        target = plan["target"]

        if target is not None:
            key = str(target).casefold()
            target_groups.setdefault(key, []).append(plan)

    for group in target_groups.values():
        if len(group) > 1:
            for plan in group:
                plan["status"] = (
                    "SKIP - multiple files share the same target filename"
                )

    planned_sources = {
        plan["path"] for plan in plans
        if plan["target"] is not None
    }

    for plan in plans:
        target = plan["target"]

        if target is None or plan["status"].startswith("SKIP"):
            continue

        if target.exists() and target not in planned_sources:
            plan["status"] = (
                "SKIP - target filename already exists"
            )

    return plans


def write_report(markdown_count, plans, backup_path=None):
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)

    eligible = sum(
        plan["status"].startswith("ELIGIBLE")
        for plan in plans
    )
    renamed = sum(
        plan["status"].startswith("RENAMED")
        for plan in plans
    )
    skipped = sum(
        plan["status"].startswith("SKIP")
        for plan in plans
    )
    not_applied = sum(
        plan["status"].startswith("NOT APPLIED")
        for plan in plans
    )
    errors = sum(
        plan["status"].startswith("ERROR")
        for plan in plans
    )

    lines = [
        "# Filename Repair Report",
        "",
        "This report concerns filename mechanics only.",
        "No YAML, headings, or file contents are modified.",
        "The script does not add the `whether-` prefix.",
        "",
        "## Summary",
        "",
        f"- Markdown files scanned: {markdown_count}",
        f"- Files requiring a filename change: {len(plans)}",
        f"- Eligible for repair: {eligible}",
        f"- Renamed: {renamed}",
        f"- Not applied: {not_applied}",
        f"- Skipped: {skipped}",
        f"- Errors: {errors}",
        "",
    ]

    if backup_path:
        lines.extend([
            f"- Verified backup: `{backup_path.relative_to(ROOT)}`",
            "",
        ])

    lines.extend([
        "## Files Requiring Attention",
        "",
    ])

    if not plans:
        lines.append("No filename defects were identified.")
        lines.append("")
    else:
        for plan in plans:
            path = plan["path"].relative_to(ROOT)
            target = plan["target"]

            lines.extend([
                f"### `{path}`",
                "",
                f"- Actual filename: `{plan['path'].name}`",
                (
                    f"- Proposed filename: `{target.name}`"
                    if target is not None
                    else "- Proposed filename: None"
                ),
                f"- Status: {plan['status']}",
                "",
            ])

    REPORT_PATH.write_text(
        "\n".join(lines),
        encoding="utf-8"
    )


def main():
    parser = argparse.ArgumentParser(
        description="Safely normalize obvious Markdown filename defects."
    )

    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--apply-sample",
        type=int,
        metavar="N",
        help="Apply repairs to the first N eligible files."
    )
    mode.add_argument(
        "--apply",
        action="store_true",
        help="Apply all eligible repairs."
    )

    args = parser.parse_args()

    if args.apply_sample is not None and args.apply_sample < 1:
        parser.error("--apply-sample must be at least 1")

    markdown_files, plans = inspect_files()
    plans = resolve_collisions(plans)

    eligible_plans = [
        plan for plan in plans
        if plan["status"].startswith("ELIGIBLE")
    ]

    selected_plans = []

    if args.apply:
        selected_plans = eligible_plans

    elif args.apply_sample is not None:
        selected_plans = eligible_plans[:args.apply_sample]

    backup_path = None

    if selected_plans:
        try:
            backup_path = make_backup()
        except Exception as error:
            print(f"BACKUP ERROR: {error}")
            print("No filenames were changed.")
            return

        for plan in selected_plans:
            try:
                plan["path"].rename(plan["target"])
                plan["status"] = "RENAMED - filename normalized"
            except Exception as error:
                plan["status"] = f"ERROR - {error}"

    selected_set = {id(plan) for plan in selected_plans}

    if selected_plans:
        for plan in eligible_plans:
            if id(plan) not in selected_set:
                plan["status"] = "NOT APPLIED - outside selected sample"

    write_report(
        markdown_count=len(markdown_files),
        plans=plans,
        backup_path=backup_path,
    )

    renamed = sum(
        plan["status"].startswith("RENAMED")
        for plan in plans
    )

    print("Filename repair process complete.")
    print(f"Markdown files scanned: {len(markdown_files)}")
    print(f"Files requiring attention: {len(plans)}")
    print(f"Files renamed: {renamed}")
    print(f"Report: {REPORT_PATH.relative_to(ROOT)}")

    if backup_path:
        print(f"Verified backup: {backup_path.relative_to(ROOT)}")

    if not selected_plans:
        print("No filename changes were applied.")


if __name__ == "__main__":
    main()
