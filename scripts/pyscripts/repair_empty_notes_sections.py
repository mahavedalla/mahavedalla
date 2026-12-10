
#!/usr/bin/env python3

"""
Mahavedalla: Empty Notes Sections Review and Repair

MODES
-----

Preview:
    python scripts/pyscripts/repair_empty_notes_sections.py

Interactive review:
    python scripts/pyscripts/repair_empty_notes_sections.py --review

Side-by-side review:
    python scripts/pyscripts/repair_empty_notes_sections.py --review --diff

Side-by-side plus separate original tab:
    python scripts/pyscripts/repair_empty_notes_sections.py --review --diff --open-original

Apply two approved repairs:
    python scripts/pyscripts/repair_empty_notes_sections.py --apply-sample 2

Apply all approved repairs:
    python scripts/pyscripts/repair_empty_notes_sections.py --apply

Undo most recent repair:
    python scripts/pyscripts/repair_empty_notes_sections.py --undo

Undo a specified repair:
    python scripts/pyscripts/repair_empty_notes_sections.py --undo questions/path/to/file.md

IMPORTANT
---------

All write operations require a timestamped backup of the entire
questions/ directory. The backup must pass verification before
any question file is modified.

Only files approved during interactive review are eligible.

Populated Notes sections are never modified.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile

from datetime import datetime
from pathlib import Path


# ============================================================
# CONFIGURATION
# ============================================================

SCRIPT_PATH = Path(__file__).resolve()
REPO_ROOT = SCRIPT_PATH.parents[2]

QUESTIONS_DIR = REPO_ROOT / "questions"
REPORT_DIR = REPO_ROOT / "scripts" / "md"

BACKUP_DIR = REPO_ROOT / "backups"

REPORT_PATH = REPORT_DIR / "empty_notes_sections_repair_report.md"
STATE_PATH = REPORT_DIR / "empty_notes_sections_review_state.json"

STANDARD_EMPTY = "<!-- Notes: -->"

COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)

NOTES_LABEL_RE = re.compile(
    r"(?im)^\s*Notes\s*:\s*$"
)


# ============================================================
# GENERAL UTILITIES
# ============================================================

def timestamp():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def backup_timestamp():
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def relative_path(path):
    try:
        return path.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return str(path)


def read_file(path):
    """Read a file without changing it."""

    try:
        raw = path.read_bytes()
        text = raw.decode("utf-8-sig")
        return text, raw, sha256_bytes(raw), None

    except (OSError, UnicodeError) as exc:
        return None, None, None, str(exc)


def write_bytes_atomic(path, data, original_mode=None):
    """
    Write through a temporary file in the same directory,
    then atomically replace the target.
    """

    path.parent.mkdir(parents=True, exist_ok=True)

    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=path.parent,
    )

    temporary_path = Path(temporary_name)

    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())

        if original_mode is not None:
            os.chmod(temporary_path, original_mode)

        os.replace(temporary_path, path)

    except Exception:
        try:
            temporary_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


# ============================================================
# FRONT MATTER AND NOTES INSPECTION
# ============================================================

def find_body(text):
    """
    Return the Markdown body after YAML front matter.

    Return None if the opening or closing YAML delimiter
    cannot be identified.
    """

    lines = text.splitlines(keepends=True)

    if not lines or lines[0].strip() != "---":
        return None

    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return "".join(lines[index + 1:])

    return None


def inspect_text(text, file_hash=None, path=""):
    """
    Classify the Notes section without modifying the file.

    Possible classifications:
        Eligible
        Already standard
        Populated Notes preserved
        No Notes section
        Manual review
    """

    body = find_body(text)

    if body is None:
        return {
            "path": path,
            "status": "Manual review",
            "detail": "Missing or malformed YAML front matter.",
            "sha256": file_hash,
        }

    comments = list(COMMENT_RE.finditer(body))

    opener_count = body.count("<!--")
    closer_count = body.count("-->")

    if (
        opener_count != closer_count
        or opener_count != len(comments)
        or closer_count != len(comments)
    ):
        return {
            "path": path,
            "status": "Manual review",
            "detail": "Unmatched or malformed HTML comment marker.",
            "sha256": file_hash,
        }

    notes_comments = []

    for comment in comments:
        content = comment.group(0)[4:-3]

        if re.search(r"\bNotes\s*:", content, re.IGNORECASE):
            notes_comments.append((comment, content))

    if not notes_comments:
        if re.search(r"(?im)^\s*Notes\s*:", body):
            return {
                "path": path,
                "status": "Manual review",
                "detail": "Notes label found outside an HTML comment.",
                "sha256": file_hash,
            }

        return {
            "path": path,
            "status": "No Notes section",
            "detail": "No Notes comment section found.",
            "sha256": file_hash,
        }

    if len(notes_comments) > 1:
        return {
            "path": path,
            "status": "Manual review",
            "detail": "More than one Notes comment section found.",
            "sha256": file_hash,
        }

    comment, content = notes_comments[0]

    label_match = NOTES_LABEL_RE.search(content)

    if not label_match:
        return {
            "path": path,
            "status": "Manual review",
            "detail": "Notes label has an unexpected format.",
            "sha256": file_hash,
        }

    before_label = content[:label_match.start()]
    after_label = content[label_match.end():]

    if before_label.strip():
        return {
            "path": path,
            "status": "Manual review",
            "detail": "Unexpected content before the Notes label.",
            "sha256": file_hash,
        }

    if after_label.strip():
        return {
            "path": path,
            "status": "Populated Notes preserved",
            "detail": "Notes contains content; no change proposed.",
            "sha256": file_hash,
        }

    if comment.group(0) == STANDARD_EMPTY:
        return {
            "path": path,
            "status": "Already standard",
            "detail": "Empty Notes section already uses the standard format.",
            "sha256": file_hash,
        }

    return {
        "path": path,
        "status": "Eligible",
        "detail": "Empty multiline Notes section can be converted.",
        "sha256": file_hash,
    }


def inspect_file(path):
    text, raw, file_hash, error = read_file(path)

    if error:
        return {
            "path": relative_path(path),
            "status": "Read error",
            "detail": error,
            "sha256": None,
        }

    return inspect_text(
        text,
        file_hash,
        relative_path(path),
    )


def make_proposed_text(text):
    """
    Return proposed text with exactly one empty Notes comment
    replaced. Refuse to proceed if the file is not eligible.
    """

    result = inspect_text(text)

    if result["status"] != "Eligible":
        raise ValueError(
            f"File is not eligible: {result['status']}"
        )

    body = find_body(text)
    comments = list(COMMENT_RE.finditer(body))

    for comment in comments:
        content = comment.group(0)[4:-3]

        if not re.search(r"\bNotes\s*:", content, re.IGNORECASE):
            continue

        proposed_body = (
            body[:comment.start()]
            + STANDARD_EMPTY
            + body[comment.end():]
        )

        body_offset = len(text) - len(body)

        return (
            text[:body_offset]
            + proposed_body
        )

    raise ValueError("Could not isolate the Notes comment.")


# ============================================================
# PERSISTENT REVIEW STATE
# ============================================================

def load_state():
    if not STATE_PATH.exists():
        return {"version": 2, "files": {}}

    try:
        data = json.loads(
            STATE_PATH.read_text(encoding="utf-8")
        )

        if not isinstance(data, dict):
            raise ValueError("Invalid state structure.")

        if not isinstance(data.get("files"), dict):
            raise ValueError("Invalid files collection.")

        return data

    except (
        OSError,
        UnicodeError,
        json.JSONDecodeError,
        ValueError,
    ) as exc:
        raise RuntimeError(
            f"Could not safely read review state:\n{exc}\n"
            "No existing decisions have been overwritten."
        )


def save_state(state):
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    temporary_path = STATE_PATH.with_suffix(".tmp")

    temporary_path.write_text(
        json.dumps(state, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    temporary_path.replace(STATE_PATH)


def get_saved_decision(state, item):
    record = state["files"].get(item["path"])

    if not isinstance(record, dict):
        return None

    if record.get("sha256") != item["sha256"]:
        return None

    decision = record.get("decision")

    if decision in {"approved", "manual_review"}:
        return decision

    return None


def record_decision(state, item, decision, action=None):
    state["files"][item["path"]] = {
        "sha256": item["sha256"],
        "decision": decision,
        "last_action": action or decision,
        "updated_at": timestamp(),
    }

    save_state(state)


# ============================================================
# BACKUP AND VERIFICATION
# ============================================================

def directory_manifest(root):
    """
    Create a manifest of all files and symlinks beneath root.
    File contents are represented by SHA-256 hashes.
    """

    manifest = {}

    for current_root, dirs, files in os.walk(
        root,
        followlinks=False,
    ):
        current = Path(current_root)

        for name in list(dirs) + files:
            path = current / name
            relative = path.relative_to(root).as_posix()

            if path.is_symlink():
                manifest[relative] = {
                    "type": "symlink",
                    "target": os.readlink(path),
                }

            elif path.is_file():
                manifest[relative] = {
                    "type": "file",
                    "sha256": sha256_bytes(path.read_bytes()),
                }

            elif path.is_dir():
                manifest[relative] = {
                    "type": "directory"
                }

    return manifest


def create_verified_backup():
    """
    Back up the complete questions directory and verify it
    before allowing any write operation.
    """

    if not QUESTIONS_DIR.is_dir():
        raise RuntimeError(
            f"Questions directory not found: {QUESTIONS_DIR}"
        )

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)

    name = f"questions_backup_{backup_timestamp()}"
    destination = BACKUP_DIR / name

    suffix = 1

    while destination.exists():
        destination = BACKUP_DIR / f"{name}_{suffix}"
        suffix += 1

    print("\nCreating full questions-directory backup...")
    print(f"Destination: {relative_path(destination)}")

    try:
        shutil.copytree(
            QUESTIONS_DIR,
            destination,
            symlinks=True,
            copy_function=shutil.copy2,
        )

        original_manifest = directory_manifest(QUESTIONS_DIR)
        backup_manifest = directory_manifest(destination)

        if original_manifest != backup_manifest:
            raise RuntimeError(
                "Backup verification failed: directory contents differ."
            )

        print("Backup verification successful.")
        return destination

    except Exception as exc:
        print(f"\nBACKUP FAILED: {exc}")
        print("No question files have been modified.")

        raise RuntimeError(
            "Aborting because a verified backup could not be established."
        )


# ============================================================
# REPORT
# ============================================================

def markdown_escape(value):
    return str(value).replace("|", "\\|").replace("\n", " ")


def write_report(items, state, extra_notes=None):
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    counts = {}
    rows = []

    for item in items:
        path = item["path"]
        status = item["status"]
        detail = item["detail"]

        record = state["files"].get(path, {})

        if record.get("decision") == "applied":
            status = "Repaired and verified"

        elif status == "Eligible":
            decision = get_saved_decision(state, item)

            if decision == "approved":
                status = "Approved for future repair"

            elif decision == "manual_review":
                status = "Flagged for manual review"

            else:
                status = "Eligible — awaiting review"

        counts[status] = counts.get(status, 0) + 1

        rows.append(
            f"| {markdown_escape(path)} "
            f"| {markdown_escape(status)} "
            f"| {markdown_escape(detail)} |"
        )

    lines = [
        "# Empty Notes Sections — Review and Repair Report",
        "",
        f"Report generated: {timestamp()}",
        "",
        "## Purpose and conventions",
        "",
        "Empty Notes sections are standardized as:",
        "",
        f"`{STANDARD_EMPTY}`",
        "",
        "Populated Notes sections retain their multiline structure.",
        "This script changes no populated Notes content.",
        "",
        "## Status Key",
        "",
        "| Status | Meaning |",
        "|---|---|",
        "| Eligible — awaiting review | Empty multiline Notes section awaiting a decision. |",
        "| Approved for future repair | Reviewer approved the file; no repair has yet been applied. |",
        "| Flagged for manual review | Reviewer selected M. |",
        "| Repaired and verified | Repair was applied and the resulting file passed verification. |",
        "| Already standard | Empty Notes section already uses the standard format. |",
        "| Populated Notes preserved | Notes contains content and is left untouched. |",
        "| No Notes section | No Notes comment section was found. |",
        "| Manual review | Structural issue or ambiguity prevents safe automatic repair. |",
        "| Read error | File could not be read. |",
        "",
        "## Summary",
        "",
        f"- Markdown files inspected: **{len(items)}**",
        "",
        "| Classification | Files |",
        "|---|---:|",
    ]

    for label in sorted(counts):
        lines.append(f"| {label} | {counts[label]} |")

    if extra_notes:
        lines.extend([
            "",
            "## Latest operation",
            "",
            extra_notes,
        ])

    lines.extend([
        "",
        "## File-by-file results",
        "",
        "| File | Status | Explanation |",
        "|---|---|---|",
    ])

    lines.extend(rows)

    lines.extend([
        "",
        "## Safety information",
        "",
        "Review decisions are stored in:",
        "",
        f"`{relative_path(STATE_PATH)}`",
        "",
        "Timestamped full-directory backups are stored outside "
        "the questions directory under:",
        "",
        f"`{relative_path(BACKUP_DIR)}`",
        "",
    ])

    REPORT_PATH.write_text(
        "\n".join(lines),
        encoding="utf-8",
    )


# ============================================================
# VS CODE REVIEW
# ============================================================

def open_in_codespaces_editor(path):
    code = shutil.which("code")

    if not code:
        print("\nVS Code command not found.")
        print(f"Open manually: {path}")
        return False

    try:
        subprocess.Popen(
            [
                code,
                "--reuse-window",
                "--goto",
                f"{path}:1:1",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        return True

    except OSError as exc:
        print(f"Could not open editor: {exc}")
        return False


def open_diff_in_codespaces_editor(
    original_path,
    proposed_text,
    open_original=False,
):
    code = shutil.which("code")

    if not code:
        print("\nVS Code command not found.")
        return None, None

    temp_path = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="",
            suffix=".md",
            prefix="mahavedalla_notes_preview_",
            delete=False,
        ) as temp_file:

            temp_file.write(proposed_text)
            temp_path = Path(temp_file.name)

        if open_original:
            subprocess.Popen(
                [
                    code,
                    "--reuse-window",
                    "--goto",
                    f"{original_path}:1:1",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

        process = subprocess.Popen(
            [
                code,
                "--reuse-window",
                "--diff",
                str(original_path),
                str(temp_path),
                "--wait",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        return process, temp_path

    except OSError as exc:
        print(f"Could not open comparison: {exc}")

        if temp_path is not None:
            temp_path.unlink(missing_ok=True)

        return None, None


# ============================================================
# INTERACTIVE REVIEW
# ============================================================

def review_files(
    items,
    state,
    show_diff=False,
    open_original=False,
):
    eligible = [
        item for item in items
        if item["status"] == "Eligible"
    ]

    pending = [
        item for item in eligible
        if get_saved_decision(state, item) is None
    ]

    if not pending:
        print("\nNo eligible files await review.")
        write_report(items, state)
        return

    print("\nInteractive Notes-section review")
    print("---------------------------------")
    print(f"Eligible files: {len(eligible)}")
    print(f"Awaiting review: {len(pending)}")

    print("\nA = Approve for future repair")
    print("M = Flag for manual review")
    print("S = Skip for now")
    print("Q = Quit")

    print("\nOriginal question files will not be modified.")

    for index, item in enumerate(pending, start=1):
        path = REPO_ROOT / item["path"]

        print("\n" + "=" * 72)
        print(f"File {index} of {len(pending)}")
        print(f"Path: {item['path']}")
        print("=" * 72)

        text, raw, current_hash, error = read_file(path)

        if error or current_hash != item["sha256"]:
            print(
                "File could not be safely reread or has changed."
            )
            print("It will be deferred for a fresh scan.")
            continue

        try:
            proposed_text = make_proposed_text(text)

        except ValueError as exc:
            print(f"Cannot prepare comparison: {exc}")
            continue

        print("\nProposed replacement:")
        print(STANDARD_EMPTY)

        diff_process = None
        preview_path = None

        if show_diff:
            diff_process, preview_path = (
                open_diff_in_codespaces_editor(
                    path,
                    proposed_text,
                    open_original=open_original,
                )
            )

        else:
            open_in_codespaces_editor(path)

        while True:
            try:
                choice = input(
                    "\nDecision [A/M/S/Q]: "
                ).strip().upper()

            except (EOFError, KeyboardInterrupt):
                choice = "Q"
                print()

            if choice in {"A", "M", "S", "Q"}:
                break

            print("Please enter A, M, S, or Q.")

        if choice == "A":
            record_decision(
                state,
                item,
                "approved",
                "approved",
            )

            print(
                "Approved for future repair. Original unchanged."
            )

        elif choice == "M":
            record_decision(
                state,
                item,
                "manual_review",
                "manual_review",
            )

            print("Flagged for manual review.")

        elif choice == "S":
            record_decision(
                state,
                item,
                "pending",
                "skipped",
            )

            print("Skipped. Will remain pending.")

        write_report(items, state)

        if diff_process is not None:
            print(
                "\nClose the side-by-side comparison tab "
                "in Codespaces."
            )

            try:
                input(
                    "Press Enter after closing it to continue: "
                )

            except (EOFError, KeyboardInterrupt):
                print()

            diff_process.wait()

        if preview_path is not None:
            preview_path.unlink(missing_ok=True)

        if choice == "Q":
            break

    write_report(items, state)

    print("\nReview session finished.")
    print(f"Report: {relative_path(REPORT_PATH)}")
    print("No question Markdown files were modified.")


# ============================================================
# APPLY APPROVED REPAIRS
# ============================================================

def get_approved_files(items, state):
    approved = []

    for item in items:
        if item["status"] != "Eligible":
            continue

        if get_saved_decision(state, item) == "approved":
            approved.append(item)

    return approved


def apply_repairs(items, state, sample_count=None):
    """
    Apply repairs only to approved files.

    Create and verify the full directory backup before
    performing the first write.
    """

    approved = get_approved_files(items, state)

    if sample_count is not None:
        approved = approved[:sample_count]

    if not approved:
        print(
            "\nNo currently approved files are eligible for repair."
        )

        write_report(
            items,
            state,
            "No repairs applied.",
        )

        return

    print("\nApproved files selected for repair:")

    for item in approved:
        print(f"  {item['path']}")

    print(f"\nNumber selected: {len(approved)}")

    confirmation = input(
        "\nProceed with these repairs? Type YES to continue: "
    ).strip()

    if confirmation != "YES":
        print("Cancelled. No files were modified.")
        return

    # Full backup must succeed before the first write.
    backup_path = create_verified_backup()

    applied_count = 0
    errors = []

    for item in approved:
        path = REPO_ROOT / item["path"]

        text, raw, current_hash, error = read_file(path)

        if error:
            errors.append(
                f"{item['path']}: read error: {error}"
            )
            continue

        if current_hash != item["sha256"]:
            errors.append(
                f"{item['path']}: file changed since approval; skipped."
            )
            continue

        # Obtain original permissions before entering the repair
        # block, so the recovery procedure can use them if needed.
        try:
            original_mode = stat.S_IMODE(path.stat().st_mode)

        except OSError as exc:
            errors.append(
                f"{item['path']}: could not read file permissions: {exc}"
            )
            continue

        try:
            proposed_text = make_proposed_text(text)

            # Preserve an existing UTF-8 BOM if present.
            has_bom = raw.startswith(b"\xef\xbb\xbf")

            proposed_bytes = (
                (b"\xef\xbb\xbf" if has_bom else b"")
                + proposed_text.encode("utf-8")
            )

            write_bytes_atomic(
                path,
                proposed_bytes,
                original_mode=original_mode,
            )

            # Verify the resulting file.
            (
                verify_text,
                verify_raw,
                verify_hash,
                verify_error,
            ) = read_file(path)

            if verify_error:
                raise RuntimeError(
                    f"Could not reread repaired file: {verify_error}"
                )

            verified = inspect_text(
                verify_text,
                verify_hash,
                item["path"],
            )

            if verified["status"] != "Already standard":
                raise RuntimeError(
                    "Post-repair verification did not identify "
                    "the standard empty Notes format."
                )

            state["files"][item["path"]] = {
                "sha256": item["sha256"],
                "decision": "applied",
                "last_action": "applied_and_verified",
                "updated_at": timestamp(),
                "original_sha256": current_hash,
                "repaired_sha256": verify_hash,
                "backup_path": relative_path(backup_path),
            }

            save_state(state)

            applied_count += 1

            print(f"Verified: {item['path']}")

        except Exception as exc:
            errors.append(
                f"{item['path']}: {exc}"
            )

            # Attempt immediate restoration from the verified backup.
            try:
                backup_file = backup_path / item["path"]
                original_bytes = backup_file.read_bytes()

                if sha256_bytes(original_bytes) != current_hash:
                    raise RuntimeError(
                        "Backup copy does not match original hash."
                    )

                write_bytes_atomic(
                    path,
                    original_bytes,
                    original_mode=original_mode,
                )

                print(
                    "Restored from backup after failed verification: "
                    f"{item['path']}"
                )

            except Exception as restore_exc:
                errors.append(
                    f"{item['path']}: RESTORATION FAILURE: "
                    f"{restore_exc}"
                )

                print(
                    "\nCRITICAL: Automatic restoration failed. "
                    "Preserve the backup and do not continue editing."
                )

    # Refresh the scan after the operation.
    refreshed_items = [
        inspect_file(path)
        for path in sorted(QUESTIONS_DIR.rglob("*.md"))
    ]

    summary = [
        f"Repairs successfully applied and verified: {applied_count}",
        f"Errors or skipped files: {len(errors)}",
        f"Verified backup: {relative_path(backup_path)}",
    ]

    if errors:
        summary.append("")
        summary.append("Issues:")
        summary.extend(
            f"- {error}" for error in errors
        )

    write_report(
        refreshed_items,
        state,
        "\n".join(summary),
    )

    print("\nRepair operation finished.")
    print(f"Successfully repaired: {applied_count}")
    print(f"Issues: {len(errors)}")
    print(f"Backup: {relative_path(backup_path)}")
    print(f"Report: {relative_path(REPORT_PATH)}")


# ============================================================
# UNDO
# ============================================================

def undo_repair(state, requested_path=None):
    """
    Restore the exact original contents of a verified repair.

    Refuses to undo if the file has changed since the repair.
    Creates and verifies a fresh full questions-directory backup
    before restoring the file.
    """

    applied = []

    for path, record in state["files"].items():
        if (
            isinstance(record, dict)
            and record.get("decision") == "applied"
            and record.get("backup_path")
        ):
            applied.append((path, record))

    if requested_path:
        normalized = requested_path.replace("\\", "/")

        matches = [
            (path, record)
            for path, record in applied
            if (
                path == normalized
                or path.endswith("/" + normalized)
            )
        ]

        if len(matches) != 1:
            raise RuntimeError(
                "Could not identify exactly one applied repair "
                f"matching: {requested_path}"
            )

        target_path, record = matches[0]

    else:
        if not applied:
            print("\nNo verified repair is available to undo.")
            return

        target_path, record = max(
            applied,
            key=lambda pair: pair[1].get("updated_at", ""),
        )

    path = REPO_ROOT / target_path
    backup_root = REPO_ROOT / record["backup_path"]
    backup_file = backup_root / target_path

    if not backup_file.is_file():
        raise RuntimeError(
            f"Original backup file not found: {backup_file}"
        )

    try:
        current_bytes = path.read_bytes()

    except OSError as exc:
        raise RuntimeError(
            f"Could not read the current file: {exc}"
        )

    current_hash = sha256_bytes(current_bytes)

    if current_hash != record.get("repaired_sha256"):
        raise RuntimeError(
            "Undo refused: the file no longer matches the verified "
            "repaired version. It may have been edited since repair."
        )

    original_bytes = backup_file.read_bytes()

    if sha256_bytes(original_bytes) != record.get("original_sha256"):
        raise RuntimeError(
            "Undo refused: the backup file does not match the "
            "recorded original hash."
        )

    print("\nFile selected for undo:")
    print(target_path)

    confirmation = input(
        "\nRestore its exact pre-repair contents? Type YES: "
    ).strip()

    if confirmation != "YES":
        print("Undo cancelled.")
        return

    # Undo is also a write operation, so create a fresh full backup.
    undo_backup = create_verified_backup()

    original_mode = stat.S_IMODE(path.stat().st_mode)

    write_bytes_atomic(
        path,
        original_bytes,
        original_mode=original_mode,
    )

    restored_bytes = path.read_bytes()

    if sha256_bytes(restored_bytes) != record["original_sha256"]:
        raise RuntimeError(
            "Undo verification failed. Preserve both backups "
            "and do not continue editing this file."
        )

    record["decision"] = "approved"
    record["sha256"] = record["original_sha256"]
    record["last_action"] = "undone_and_verified"
    record["updated_at"] = timestamp()

    record["undo_backup_path"] = relative_path(undo_backup)

    record.pop("original_sha256", None)
    record.pop("repaired_sha256", None)
    record.pop("backup_path", None)

    save_state(state)

    items = [
        inspect_file(file_path)
        for file_path in sorted(QUESTIONS_DIR.rglob("*.md"))
    ]

    write_report(
        items,
        state,
        (
            f"Undo successfully verified for: {target_path}\n"
            f"Fresh pre-undo backup: {relative_path(undo_backup)}"
        ),
    )

    print("\nUndo successfully completed and verified.")
    print(f"Restored: {target_path}")
    print(f"Fresh backup: {relative_path(undo_backup)}")


# ============================================================
# MAIN
# ============================================================

def main():
    parser = argparse.ArgumentParser(
        description=(
            "Review and repair empty Mahavedalla Notes sections."
        )
    )

    modes = parser.add_mutually_exclusive_group()

    modes.add_argument(
        "--apply-sample",
        type=int,
        metavar="N",
        help="Apply repairs to N previously approved files.",
    )

    modes.add_argument(
        "--apply",
        action="store_true",
        help="Apply repairs to all currently approved files.",
    )

    modes.add_argument(
        "--undo",
        nargs="?",
        const="__LATEST__",
        metavar="PATH",
        help="Undo the latest repair or a specified repaired file.",
    )

    parser.add_argument(
        "--review",
        action="store_true",
        help="Interactively review eligible files.",
    )

    parser.add_argument(
        "--diff",
        action="store_true",
        help="Open side-by-side original/proposed comparison.",
    )

    parser.add_argument(
        "--open-original",
        action="store_true",
        help="Also open the original in a separate editor tab.",
    )

    args = parser.parse_args()

    if (
        args.apply_sample is not None
        and args.apply_sample < 1
    ):
        parser.error("--apply-sample must be at least 1.")

    if args.diff and not args.review:
        parser.error("--diff requires --review.")

    if args.open_original and not args.diff:
        parser.error("--open-original requires --diff.")

    if (
        args.undo is not None
        and args.undo == "__LATEST__"
    ):
        requested_undo = None

    else:
        requested_undo = args.undo

    if not QUESTIONS_DIR.is_dir():
        raise SystemExit(
            f"Questions directory not found: {QUESTIONS_DIR}"
        )

    try:
        state = load_state()

    except RuntimeError as exc:
        raise SystemExit(str(exc))

    # Undo only needs the saved repair state and selected file.
    if args.undo is not None:
        undo_repair(state, requested_undo)
        return

    # Scan before preview, review, or apply.
    print("Scanning question Markdown files...")

    paths = sorted(QUESTIONS_DIR.rglob("*.md"))

    items = [
        inspect_file(path)
        for path in paths
    ]

    if args.review:
        review_files(
            items,
            state,
            show_diff=args.diff,
            open_original=args.open_original,
        )
        return

    if args.apply or args.apply_sample is not None:
        sample_count = (
            args.apply_sample
            if args.apply_sample is not None
            else None
        )

        apply_repairs(
            items,
            state,
            sample_count=sample_count,
        )
        return

    # Default: strictly read-only preview.
    write_report(items, state)

    eligible = sum(
        item["status"] == "Eligible"
        for item in items
    )

    approved = len(
        get_approved_files(items, state)
    )

    print("\nNotes-section audit complete.")
    print(f"Markdown files inspected: {len(items)}")
    print(f"Eligible empty Notes sections: {eligible}")
    print(f"Approved files ready for repair: {approved}")
    print(f"Report: {relative_path(REPORT_PATH)}")

    print("\nNo question Markdown files were modified.")


if __name__ == "__main__":
    main()
