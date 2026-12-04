
from pathlib import Path
from datetime import datetime
import hashlib
import re
import shutil
import sys


ROOT = Path(__file__).resolve().parents[2]
QUESTIONS_DIR = ROOT / "questions"
REPORT_PATH = ROOT / "scripts" / "md" / "trailing_whitespace_report.md"
BACKUP_DIR = ROOT / "backups"

TRAILING_WHITESPACE = re.compile(rb"[ \t]+$")


def split_line_ending(raw_line):
    """Separate line content from its original line-ending characters."""
    if raw_line.endswith(b"\r\n"):
        return raw_line[:-2], b"\r\n"
    if raw_line.endswith(b"\n") or raw_line.endswith(b"\r"):
        return raw_line[:-1], raw_line[-1:]
    return raw_line, b""


def inspect_data(data):
    """Return trailing-whitespace findings without changing the data."""
    findings = []

    for line_number, raw_line in enumerate(data.splitlines(keepends=True), start=1):
        line, _ = split_line_ending(raw_line)
        match = TRAILING_WHITESPACE.search(line)

        if not match:
            continue

        whitespace = match.group()
        content = line[:match.start()]

        if not content:
            kind = "Whitespace on blank line"
        elif len(whitespace) >= 2 and set(whitespace) == {32}:
            kind = "Possible intentional Markdown line break"
        elif b"\t" in whitespace:
            kind = "Trailing tab or mixed whitespace"
        else:
            kind = "Trailing space"

                preserve = (
            len(whitespace) >= 2
            and set(whitespace) == {32}
        )

        findings.append({
            "line": line_number,
            "kind": kind,
            "count": len(whitespace),
            "whitespace": (
                whitespace.decode("ascii")
                .replace(" ", "space")
                .replace("\t", "tab")
            ),
            "preserve": preserve,
        })

    return findings


def repair_data(data):
    """Remove trailing spaces and tabs while preserving line endings."""
    repaired_lines = []

    for raw_line in data.splitlines(keepends=True):
        line, ending = split_line_ending(raw_line)
        line = TRAILING_WHITESPACE.sub(b"", line)
        repaired_lines.append(line + ending)

    return b"".join(repaired_lines)


def sha256_file(path):
    digest = hashlib.sha256()

    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)

    return digest.hexdigest()


def get_file_manifest(directory):
    """Return relative file paths and SHA-256 hashes."""
    manifest = {}

    for path in sorted(directory.rglob("*")):
        if path.is_file():
            relative = path.relative_to(directory).as_posix()
            manifest[relative] = sha256_file(path)

    return manifest


def create_verified_backup():
    """Back up the entire questions directory and verify every file."""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup_root = BACKUP_DIR / f"questions_backup_{timestamp}"
    backup_questions = backup_root / "questions"

    if backup_root.exists():
        raise RuntimeError(f"Backup destination already exists: {backup_root}")

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)

    original_manifest = get_file_manifest(QUESTIONS_DIR)

    shutil.copytree(QUESTIONS_DIR, backup_questions)

    backup_manifest = get_file_manifest(backup_questions)

    if original_manifest != backup_manifest:
        shutil.rmtree(backup_root, ignore_errors=True)
        raise RuntimeError(
            "Backup verification failed. No question files were modified."
        )

    return backup_root, len(original_manifest)


def write_report(results, mode, scanned_count, backup_info=None):
    """Write a Markdown report with clearly separated file categories."""
    affected = [
        item for item in results
        if item["findings"] and item["status"] != "ERROR"
    ]
    unaffected = [
        item for item in results
        if not item["findings"] and item["status"] != "ERROR"
    ]
    errors = [item for item in results if item["status"] == "ERROR"]

    total_findings = sum(len(item["findings"]) for item in results)
    total_blank = sum(
        f["kind"] == "Whitespace on blank line"
        for item in results for f in item["findings"]
    )
    total_hard_breaks = sum(
        f["kind"] == "Possible intentional Markdown line break"
        for item in results for f in item["findings"]
    )
    total_tabs = sum(
        "tab" in f["whitespace"]
        for item in results for f in item["findings"]
    )

    repaired = [item for item in results if item["status"] == "REPAIRED"]
    repair_errors = [
        item for item in results
        if item["status"].startswith("ERROR")
    ]

    lines = [
        "# Trailing Whitespace Audit and Repair",
        "",
        f"- Mode: **{mode}**",
        f"- Directory scanned: `{QUESTIONS_DIR.relative_to(ROOT)}`",
        f"- Markdown files scanned: {scanned_count}",
        "",
        "## Summary",
        "",
        f"- Files with trailing whitespace: {len(affected)}",
        f"- Files without trailing whitespace: {len(unaffected)}",
        f"- Files with errors: {len(errors)}",
        f"- Lines with trailing whitespace: {total_findings}",
        f"- Blank lines with whitespace: {total_blank}",
        f"- Possible intentional Markdown line breaks: {total_hard_breaks}",
        f"- Lines with trailing tabs: {total_tabs}",
        f"- Files successfully repaired: {len(repaired)}",
        f"- Repair errors: {len(repair_errors)}",
        "",
    ]

    if backup_info:
        backup_path, backup_file_count = backup_info
        lines.extend([
            "## Backup",
            "",
            f"- Backup location: `{backup_path.relative_to(ROOT).as_posix()}`",
            f"- Files backed up and verified: {backup_file_count}",
            "- Verification: successful",
            "",
        ])

    lines.extend([
        "## Files Requiring Repair",
        "",
    ])

    if not affected:
        lines.append("No files requiring repair were found.")
        lines.append("")
    else:
        for item in affected:
            relative = item["path"].relative_to(ROOT).as_posix()
            lines.extend([
                f"### `{relative}`",
                "",
                f"- Status: {item['status']}",
                "",
                "| Line | Finding | Trailing characters |",
                "|---:|---|---|",
            ])

            for finding in item["findings"]:
                lines.append(
                    f"| {finding['line']} | {finding['kind']} "
                    f"| {finding['count']} ({finding['whitespace']}) |"
                )

            lines.append("")

    lines.extend([
        "## Files Already Conforming",
        "",
    ])

    if not unaffected:
        lines.append("No unaffected files.")
    else:
        for item in unaffected:
            relative = item["path"].relative_to(ROOT).as_posix()
            lines.append(f"- `{relative}`")

    lines.extend(["", "## Files Requiring Review", ""])

    if not errors:
        lines.append("No read or repair errors.")
    else:
        for item in errors:
            relative = item["path"].relative_to(ROOT).as_posix()
            lines.append(f"- `{relative}` — {item['status']}")

    lines.extend([
        "",
        "## Repair Scope",
        "",
        "- Trailing spaces and tabs were removed from line endings.",
        "- Original line-ending characters were preserved.",
        "- No other file content was intentionally changed.",
        "- Possible intentional Markdown line breaks were included in the repair.",
        "",
    ])

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(
        "\n".join(lines).rstrip() + "\n",
        encoding="utf-8",
    )


def main():
    if not QUESTIONS_DIR.is_dir():
        raise SystemExit(f"Questions directory not found: {QUESTIONS_DIR}")

    if len(sys.argv) == 1:
        mode = "READ-ONLY"
        sample_size = None
    elif len(sys.argv) == 2 and sys.argv[1] == "--apply":
        mode = "GLOBAL APPLICATION"
        sample_size = None
    elif (
        len(sys.argv) == 3
        and sys.argv[1] == "--apply-sample"
    ):
        try:
            sample_size = int(sys.argv[2])
            if sample_size < 1:
                raise ValueError
        except ValueError:
            raise SystemExit(
                "Sample size must be a positive integer."
            )
        mode = f"SAMPLE APPLICATION ({sample_size} files)"
    else:
        raise SystemExit(
            "Usage:\n"
            "  python scripts/pyscripts/find_trailing_whitespace.py\n"
            "  python scripts/pyscripts/find_trailing_whitespace.py --apply-sample N\n"
            "  python scripts/pyscripts/find_trailing_whitespace.py --apply"
        )

    files = sorted(QUESTIONS_DIR.rglob("*.md"))
    results = []

    for path in files:
        try:
            data = path.read_bytes()
            findings = inspect_data(data)

            results.append({
                "path": path,
                "original": data,
                "findings": findings,
                "status": "REQUIRES REPAIR" if findings else "CONFORMING",
            })

        except Exception as error:
            results.append({
                "path": path,
                "original": None,
                "findings": [],
                "status": f"ERROR - {error}",
            })

    affected = [
        item for item in results
        if item["findings"] and item["original"] is not None
    ]

    selected = []

    if mode == "SAMPLE APPLICATION":
        selected = affected[:sample_size]
    elif mode == "GLOBAL APPLICATION":
        selected = affected

    backup_info = None

    if selected:
        print("Creating and verifying a complete questions-folder backup...")

        try:
            backup_path, backup_count = create_verified_backup()
            backup_info = (backup_path, backup_count)
        except Exception as error:
            raise SystemExit(
                f"Backup failed. No repairs were applied.\n{error}"
            )

        print(f"Backup verified: {backup_path.relative_to(ROOT)}")

        for item in selected:
            try:
                repaired_data = repair_data(item["original"])
                item["path"].write_bytes(repaired_data)
                item["status"] = "REPAIRED"
            except Exception as error:
                item["status"] = f"ERROR - {error}"

    elif mode != "READ-ONLY":
        print("No affected files were selected. No backup was necessary.")

    write_report(results, mode, len(files), backup_info)

    repaired_count = sum(
        item["status"] == "REPAIRED" for item in results
    )
    error_count = sum(
        item["status"].startswith("ERROR") for item in results
    )

    print()
    print("Trailing whitespace operation complete.")
    print(f"Mode: {mode}")
    print(f"Markdown files scanned: {len(files)}")
    print(f"Files requiring repair: {len(affected)}")
    print(f"Files successfully repaired: {repaired_count}")
    print(f"Files with errors: {error_count}")
    print(f"Report: {REPORT_PATH.relative_to(ROOT)}")

    if backup_info:
        print(f"Verified backup: {backup_info[0].relative_to(ROOT)}")


if __name__ == "__main__":
    main()
