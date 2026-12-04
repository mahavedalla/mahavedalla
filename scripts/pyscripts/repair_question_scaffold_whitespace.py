
from pathlib import Path
from datetime import datetime
import argparse
import hashlib
import re
import shutil


ROOT = Path(__file__).resolve().parents[2]
QUESTIONS_DIR = ROOT / "questions"
REPORT_PATH = ROOT / "scripts" / "md" / "question_scaffold_whitespace_report.md"
BACKUP_DIR = ROOT / "backups"


def sha256_file(path):
    digest = hashlib.sha256()

    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)

    return digest.hexdigest()


def directory_manifest(directory):
    manifest = {}

    for path in sorted(directory.rglob("*")):
        if path.is_file():
            relative = path.relative_to(directory).as_posix()
            manifest[relative] = sha256_file(path)

    return manifest


def make_backup():
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup_root = BACKUP_DIR / f"questions_backup_{timestamp}"
    backup_questions = backup_root / "questions"

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)

    if backup_root.exists():
        raise RuntimeError(
            f"Backup destination already exists: {backup_root}"
        )

    shutil.copytree(QUESTIONS_DIR, backup_questions)

    if directory_manifest(QUESTIONS_DIR) != directory_manifest(
        backup_questions
    ):
        shutil.rmtree(backup_root, ignore_errors=True)
        raise RuntimeError(
            "Backup verification failed. No files were modified."
        )

    return backup_root


def split_line(line):
    if line.endswith("\r\n"):
        return line[:-2], "\r\n"
    if line.endswith("\n"):
        return line[:-1], "\n"
    if line.endswith("\r"):
        return line[:-1], "\r"
    return line, ""


def inspect_file(path):
    try:
        original = path.read_bytes()
        text = original.decode("utf-8")
    except Exception as error:
        return {
            "path": path,
            "changes": [],
            "repaired": None,
            "error": str(error),
        }

    lines = text.splitlines(keepends=True)
    repaired_lines = []
    changes = []

    in_front_matter = False
    front_matter_closed = False

    for line_number, line in enumerate(lines, start=1):
        content, ending = split_line(line)
        repaired = content

        # Identify YAML front matter.
        if line_number == 1 and content == "---":
            in_front_matter = True
        elif in_front_matter and content == "---":
            in_front_matter = False
            front_matter_closed = True

        # Repair empty YAML values only.
        elif in_front_matter:
            match = re.fullmatch(
                r"([A-Za-z][A-Za-z0-9 _-]*:)[ \t]+",
                content
            )

            if match:
                repaired = match.group(1)
                changes.append({
                    "line": line_number,
                    "type": "Empty YAML field",
                    "before": repr(content),
                    "after": repr(repaired),
                })

        # Repair comment opener only when immediately followed by a
        # line break. Do not alter any other body whitespace.
        elif front_matter_closed:
            if content == "<!-- " and ending:
                repaired = "<!--"
                changes.append({
                    "line": line_number,
                    "type": "Comment opener",
                    "before": repr(content),
                    "after": repr(repaired),
                })

        repaired_lines.append(repaired + ending)

    repaired_text = "".join(repaired_lines)

    return {
        "path": path,
        "changes": changes,
        "repaired": repaired_text.encode("utf-8"),
        "error": None,
    }


def write_report(results, selected_paths=None, backup_path=None):
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)

    eligible = [
        result for result in results
        if result["changes"]
    ]

    already_conforming = [
        result for result in results
        if not result["changes"] and not result["error"]
    ]

    errors = [
        result for result in results
        if result["error"]
    ]

    repaired_count = sum(
        result["path"] in (selected_paths or set())
        and result.get("status") == "REPAIRED"
        for result in results
    )

    lines = [
        "# Question YAML and Comment Opener Whitespace Repair Report",
        "",
        "This script performs only two narrowly defined repairs:",
        "",
        "1. Removes whitespace after the colon in empty YAML fields.",
        "2. Changes `<!-- ` to `<!--` when immediately followed by a line break.",
        "",
        "All other content and whitespace are preserved.",
        "",
        "## Summary",
        "",
        f"- Markdown files inspected: {len(results)}",
        f"- Files requiring repair: {len(eligible)}",
        f"- Already conforming files: {len(already_conforming)}",
        f"- Files with read errors: {len(errors)}",
        f"- Files repaired in this run: {repaired_count}",
        "",
    ]

    if backup_path:
        lines.extend([
            f"- Verified backup: `{backup_path.relative_to(ROOT)}`",
            "",
        ])

    lines.extend([
        "---",
        "",
        "## 1. Files Requiring Repair",
        "",
    ])

    if not eligible:
        lines.extend(["No files require repair.", ""])

    for result in eligible:
        lines.extend([
            f"### `{result['path'].relative_to(ROOT)}`",
            "",
        ])

        if selected_paths is None:
            status = "PREVIEW ONLY"
        elif result["path"] in selected_paths:
            status = result.get("status", "SELECTED")
        else:
            status = "NOT APPLIED - outside selected sample"

        lines.extend([
            f"- Status: {status}",
            "",
            "| Line | Repair type | Before | After |",
            "|---:|---|---|---|",
        ])

        for change in result["changes"]:
            lines.append(
                f"| {change['line']} | {change['type']} "
                f"| `{change['before']}` | `{change['after']}` |"
            )

        lines.append("")

    lines.extend([
        "---",
        "",
        "## 2. Already Conforming Files",
        "",
    ])

    if not already_conforming:
        lines.extend(["No files in this category.", ""])

    for result in already_conforming:
        lines.append(
            f"- `{result['path'].relative_to(ROOT)}`"
        )

    lines.extend([
        "",
        "---",
        "",
        "## 3. Files with Read Errors",
        "",
    ])

    if not errors:
        lines.extend(["No read errors.", ""])

    for result in errors:
        lines.extend([
            f"### `{result['path'].relative_to(ROOT)}`",
            "",
            f"- Error: {result['error']}",
            "",
        ])

    REPORT_PATH.write_text(
        "\n".join(lines),
        encoding="utf-8",
    )


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Repair whitespace in empty YAML values and comment openers."
        )
    )

    mode = parser.add_mutually_exclusive_group()

    mode.add_argument(
        "--apply-sample",
        type=int,
        metavar="N",
        help="Repair the first N eligible files."
    )

    mode.add_argument(
        "--apply",
        action="store_true",
        help="Repair all eligible files."
    )

    args = parser.parse_args()

    if args.apply_sample is not None and args.apply_sample < 1:
        parser.error("--apply-sample must be at least 1")

    markdown_files = sorted(
        path for path in QUESTIONS_DIR.rglob("*")
        if path.is_file() and path.suffix.lower() == ".md"
    )

    results = [
        inspect_file(path)
        for path in markdown_files
    ]

    eligible = [
        result for result in results
        if result["changes"] and not result["error"]
    ]

    if args.apply:
        selected = eligible
    elif args.apply_sample is not None:
        selected = eligible[:args.apply_sample]
    else:
        selected = []

    selected_paths = {
        result["path"] for result in selected
    }

    backup_path = None

    if selected:
        try:
            backup_path = make_backup()
        except Exception as error:
            print(f"BACKUP ERROR: {error}")
            print("No files were modified.")
            return

        for result in selected:
            try:
                result["path"].write_bytes(result["repaired"])
                result["status"] = "REPAIRED"
            except Exception as error:
                result["status"] = f"ERROR - {error}"

    write_report(
        results,
        selected_paths=selected_paths,
        backup_path=backup_path,
    )

    repaired_count = sum(
        result.get("status") == "REPAIRED"
        for result in results
    )

    print("Whitespace repair process complete.")
    print(f"Markdown files inspected: {len(markdown_files)}")
    print(f"Files requiring repair: {len(eligible)}")
    print(f"Files repaired: {repaired_count}")
    print(f"Report: {REPORT_PATH.relative_to(ROOT)}")

    if backup_path:
        print(f"Verified backup: {backup_path.relative_to(ROOT)}")

    if not selected:
        print("No files were modified.")


if __name__ == "__main__":
    main()
