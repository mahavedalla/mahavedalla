
#!/usr/bin/env python3

"""
Mahavedalla: Empty Notes Section Repair

DEFAULT PREVIEW (READ-ONLY)
    python scripts/pyscripts/repair_empty_notes_sections.py

AUTOMATIC SAMPLE REPAIR (NO INDIVIDUAL REVIEW)
    python scripts/pyscripts/repair_empty_notes_sections.py --apply-sample 2

AUTOMATIC GLOBAL REPAIR (NO INDIVIDUAL REVIEW)
    python scripts/pyscripts/repair_empty_notes_sections.py --apply

INTERACTIVE SAMPLE REVIEW AND REPAIR
    python scripts/pyscripts/repair_empty_notes_sections.py --review-apply --diff --limit 2

INTERACTIVE REVIEW OF ALL ELIGIBLE FILES
    python scripts/pyscripts/repair_empty_notes_sections.py --review-apply --diff

UNDO MOST RECENT REPAIR
    python scripts/pyscripts/repair_empty_notes_sections.py --undo

UNDO A PARTICULAR REPAIR
    python scripts/pyscripts/repair_empty_notes_sections.py --undo questions/path/to/file.md

AUTOMATIC APPLICATION
    --apply repairs every file classified as Eligible.
    --apply-sample N repairs at most N eligible files.
    Neither mode asks for individual approval.

INTERACTIVE DECISIONS
    A = Approve and immediately apply repair
    M = Flag for manual review; do not modify
    S = Skip for now; do not modify
    O = Open the original file for inspection
    Q = Quit

EDITOR WORKFLOW
    The comparison remains open while a decision is made.
    After the decision, the script waits for you to close it.
    After a successful repair, the repaired original file opens
    for inspection; the script waits for you to close that tab.

SAFETY
    Before any automatic or interactive modification, the entire
    questions directory is backed up and verified.

    Automatic modes modify only files classified as Eligible.
    Interactive mode modifies only files receiving an A decision.

    Each repair is checked against the original and its backup,
    then verified after writing. Populated Notes sections are never
    modified. Ambiguous sections are left for manual review.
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

REPORT_PATH = REPORT_DIR / "report_empty_notes_sections.md"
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
    """Read a file without modifying it."""

    try:
        raw = path.read_bytes()
        text = raw.decode("utf-8-sig")

        return (
            text,
            raw,
            sha256_bytes(raw),
            None,
        )

    except (OSError, UnicodeError) as exc:
        return None, None, None, str(exc)


def write_bytes_atomic(path, data, original_mode=None):
    """Write safely using a temporary file and atomic replacement."""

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
        temporary_path.unlink(missing_ok=True)
        raise


# ============================================================
# NOTES SECTION INSPECTION
# ============================================================

def find_body(text):
    """Return the body following YAML front matter."""

    lines = text.splitlines(keepends=True)

    if not lines or lines[0].strip() != "---":
        return None

    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return "".join(lines[index + 1:])

    return None


def inspect_text(text, file_hash=None, path=""):
    """
    Classify a Notes section without changing the file.

    Classifications:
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
    """Replace the single eligible empty Notes comment."""

    result = inspect_text(text)

    if result["status"] != "Eligible":
        raise ValueError(
            f"File is not eligible: {result['status']}"
        )

    body = find_body(text)

    for comment in COMMENT_RE.finditer(body):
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
        return {"version": 3, "files": {}, "repair_runs": {}, "latest_repair_run_id": None}

    try:
        data = json.loads(
            STATE_PATH.read_text(encoding="utf-8")
        )

        if not isinstance(data, dict):
            raise ValueError("Invalid state structure.")

        if not isinstance(data.get("files"), dict):
            raise ValueError("Invalid files collection.")

        data.setdefault("version", 3)
        data.setdefault("repair_runs", {})
        data.setdefault("latest_repair_run_id", None)
        if not isinstance(data["repair_runs"], dict):
            raise ValueError("Invalid repair-runs collection.")

        return data

    except (
        OSError,
        UnicodeError,
        json.JSONDecodeError,
        ValueError,
    ) as exc:
        raise RuntimeError(
            f"Could not safely read review state: {exc}"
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
    """Create a content manifest for files, directories, and symlinks."""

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
                    "type": "directory",
                }

    return manifest


def create_verified_backup():
    """Back up and verify the complete questions directory."""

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
                "Backup verification failed: contents differ."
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


def write_report(items, state, operation_notes=None):
    """Write a report that distinguishes this run from earlier repairs."""

    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    counts = {}
    rows = []
    latest_run_id = state.get("latest_repair_run_id")

    for item in items:
        path = item["path"]
        status = item["status"]
        detail = item["detail"]
        record = state["files"].get(path, {})

        if isinstance(record, dict) and record.get("decision") == "applied":
            repaired_hash = record.get("repaired_sha256")
            current_hash = item.get("sha256")

            if not repaired_hash:
                status = "Prior repair record — verification unknown"
                detail += " A legacy repair record exists, but it has no recorded repaired-file hash."
            elif current_hash != repaired_hash:
                status = "Previously repaired — file subsequently changed"
                detail += " The current file hash differs from the hash recorded immediately after repair."
            elif record.get("repair_run_id") == latest_run_id and latest_run_id:
                status = "Repaired in latest run — verified"
                detail = "Empty Notes section converted to the standard format; post-write content hash verified."
            else:
                status = "Previously repaired — still verified"
                detail += " Matches the hash recorded after an earlier successful repair."

        elif status == "Already standard":
            status = "Already standard — pre-existing or provenance unknown"
            detail += " The file is standard now; no matching successful repair record establishes when it became standard."

        elif status == "Eligible":
            decision = get_saved_decision(state, item)
            if decision == "approved":
                status = "Approved for future repair"
            elif decision == "manual_review":
                status = "Flagged for manual review"
            else:
                status = "Eligible — not yet repaired"

        counts[status] = counts.get(status, 0) + 1
        rows.append(
            f"| {markdown_escape(path)} "
            f"| {markdown_escape(status)} "
            f"| {markdown_escape(detail)} |"
        )

    latest_run = state.get("repair_runs", {}).get(latest_run_id, {}) if latest_run_id else {}
    # Derive this list from the per-file records and current hashes rather
    # than trusting a separately maintained counter or stale run summary.
    repaired_files = sorted(
        item["path"]
        for item in items
        if (
            isinstance(state["files"].get(item["path"]), dict)
            and state["files"][item["path"]].get("decision") == "applied"
            and state["files"][item["path"]].get("repair_run_id") == latest_run_id
            and state["files"][item["path"]].get("repaired_sha256") == item.get("sha256")
        )
    ) if latest_run_id else []

    lines = [
        "# Empty Notes Sections — Review and Repair Report",
        "",
        f"Report generated: {timestamp()}",
        "",
        "## Purpose",
        "",
        f"Empty Notes sections are standardized as `{STANDARD_EMPTY}`.",
        "Populated Notes sections retain their multiline structure.",
        "",
        "## Status Key",
        "",
        "| Status | Meaning |",
        "|---|---|",
        "| Repaired in latest run — verified | This run changed the file and verified its resulting content hash. |",
        "| Previously repaired — still verified | An earlier repair record exists and the current file still matches its recorded repaired hash. |",
        "| Previously repaired — file subsequently changed | A prior repair record exists, but the current content no longer matches its recorded repaired hash. |",
        "| Prior repair record — verification unknown | A legacy repair record exists without a recorded post-repair hash. |",
        "| Already standard — pre-existing or provenance unknown | Standard format, with no matching successful repair record proving when it was introduced. |",
        "| Eligible — not yet repaired | Safe to standardize; no repair has yet been applied. |",
        "| Approved for future repair | Previously approved interactively but not yet repaired. |",
        "| Flagged for manual review | Reviewer selected M; file was not modified. |",
        "| Populated Notes preserved | Contains content; left untouched. |",
        "| No Notes section | No Notes comment found. |",
        "| Manual review | Structural ambiguity prevents safe repair. |",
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

    if latest_run:
        lines.extend([
            "",
            "## Latest repair run",
            "",
            f"- Run ID: `{latest_run_id}`",
            f"- Mode: {latest_run.get('mode', 'unknown')}",
            f"- Started: {latest_run.get('started_at', 'unknown')}",
            f"- Files selected: {latest_run.get('selected_count', 'unknown')}",
            f"- Repairs verified in this run: {len(repaired_files)}",
            "",
            "Files repaired in this run:",
            "",
        ])
        if repaired_files:
            lines.extend(f"- `{path}`" for path in repaired_files)
        else:
            lines.append("- None")

    if operation_notes:
        lines.extend(["", "## Latest operation notes", "", operation_notes])

    lines.extend([
        "",
        "## File-by-file results",
        "",
        "| File | Status | Explanation |",
        "|---|---|---|",
        *rows,
        "",
        "## Safety information",
        "",
        f"Review state: `{relative_path(STATE_PATH)}`",
        "",
        f"Full-directory backups: `{relative_path(BACKUP_DIR)}`",
        "",
    ])

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")


# ============================================================
# EDITOR COMPARISON
# ============================================================

def open_diff(original_path, proposed_text):
    """
    Open a VS Code side-by-side comparison.

    The CLI's --wait option keeps the process alive until the
    comparison editor is closed. The command runs in the background,
    leaving the terminal available for the decision prompt.
    """

    code = shutil.which("code")

    if not code:
        print("\nWARNING: VS Code command 'code' was not found.")
        print("The comparison could not be opened automatically.")
        return None, None

    temporary_path = None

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
            temporary_path = Path(temp_file.name)

        process = subprocess.Popen(
            [
                code,
                "--reuse-window",
                "--wait",
                "--diff",
                str(original_path),
                str(temporary_path),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        return process, temporary_path

    except OSError as exc:
        print(f"\nCould not open comparison: {exc}")

        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)

        return None, None


def wait_for_comparison_close(process, temporary_path):
    """
    Wait until the user closes the comparison editor, then remove
    the temporary proposed-version file.

    VS Code's CLI does not provide a reliable supported mechanism
    for forcibly closing an arbitrary editor tab. Its --wait option
    lets this script wait for the user's closure instead.
    """

    if process is not None:
        print(
            "\nPlease close the side-by-side comparison tab "
            "in the editor."
        )

        try:
            process.wait()

        except KeyboardInterrupt:
            print(
                "\nInterrupted while waiting. Close the comparison "
                "tab before continuing."
            )
            try:
                process.wait()
            except Exception:
                pass

    if temporary_path is not None:
        temporary_path.unlink(missing_ok=True)


def open_file_and_wait(path, description="file"):
    """
    Open a file in VS Code and wait until the user closes its tab.

    This returns focus to the terminal workflow without requiring
    the user to press Enter.
    """

    code = shutil.which("code")

    if not code:
        print(
            f"\nWARNING: VS Code command 'code' was not found. "
            f"Could not automatically open the {description}."
        )
        return False

    print(
        f"\nOpening {description} for inspection:"
        f"\n{relative_path(path)}"
    )
    print("Close its editor tab when you are finished inspecting it.")

    try:
        subprocess.run(
            [
                code,
                "--reuse-window",
                "--wait",
                str(path),
            ],
            check=False,
        )
        return True

    except OSError as exc:
        print(f"\nCould not open {description}: {exc}")
        return False


# ============================================================
# APPLY ONE REPAIR
# ============================================================

def apply_one_repair(item, state, backup_path, run_id=None):
    """
    Apply and verify one repair.

    The caller must already have created a verified backup.
    """

    path = REPO_ROOT / item["path"]

    text, raw, current_hash, error = read_file(path)

    if error:
        raise RuntimeError(f"Could not read file: {error}")

    if current_hash != item["sha256"]:
        raise RuntimeError(
            "File changed after scanning. Repair refused."
        )

    # Confirm that the backup copy matches the current original.
    backup_relative_path = Path(item["path"]).relative_to("questions")
    backup_file = backup_path / backup_relative_path

    if not backup_file.is_file():
        raise RuntimeError("Original file missing from backup.")

    backup_bytes = backup_file.read_bytes()

    if sha256_bytes(backup_bytes) != current_hash:
        raise RuntimeError(
            "Backup copy does not match the original file."
        )

    original_mode = stat.S_IMODE(path.stat().st_mode)

    proposed_text = make_proposed_text(text)

    has_bom = raw.startswith(b"\xef\xbb\xbf")

    proposed_bytes = (
        (b"\xef\xbb\xbf" if has_bom else b"")
        + proposed_text.encode("utf-8")
    )

    # Preserve any prior state record so a failed repair cannot leave
    # the in-memory report claiming that an unsuccessful change worked.
    previous_state_record = state["files"].get(item["path"])
    if isinstance(previous_state_record, dict):
        previous_state_record = dict(previous_state_record)

    write_bytes_atomic(
        path,
        proposed_bytes,
        original_mode=original_mode,
    )

    try:
        verify_text, verify_raw, verify_hash, verify_error = (
            read_file(path)
        )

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
                "Post-repair verification failed."
            )

        # Save the successful operation in persistent state.
        state["files"][item["path"]] = {
            "sha256": current_hash,
            "decision": "applied",
            "last_action": "applied_and_verified",
            "updated_at": timestamp(),
            "original_sha256": current_hash,
            "repaired_sha256": verify_hash,
            "backup_path": relative_path(backup_path),
            "repair_run_id": run_id,
        }

        save_state(state)

        return verify_hash

    except Exception:
        # Restore the original if verification or state saving fails.
        write_bytes_atomic(
            path,
            backup_bytes,
            original_mode=original_mode,
        )

        restored_hash = sha256_bytes(path.read_bytes())

        if restored_hash != current_hash:
            raise RuntimeError(
                "Repair failed AND automatic restoration failed. "
                "Preserve the backup and stop editing this file."
            )

        # Restore the in-memory state to its pre-repair value.
        if previous_state_record is None:
            state["files"].pop(item["path"], None)
        else:
            state["files"][item["path"]] = previous_state_record

        raise


# ============================================================
# AUTOMATIC APPLICATION
# ============================================================

def apply_automatically(items, state, limit=None):
    """
    Apply eligible repairs without individual review.

    A single verified backup of the complete questions directory is
    created before the first write. Each file is then independently
    checked and repaired by apply_one_repair(). If a repair fails,
    that file is restored by apply_one_repair() where possible and
    this automatic run stops rather than proceeding after an error.
    """

    eligible = [
        item for item in items
        if item["status"] == "Eligible"
    ]

    if limit is not None:
        eligible = eligible[:limit]

    mode_label = (
        f"automatic sample of up to {limit} files"
        if limit is not None
        else "automatic global application"
    )

    print("\n" + "=" * 76)
    print("AUTOMATIC NOTES-SECTION REPAIR")
    print("=" * 76)
    print(f"Mode: {mode_label}")
    print(f"Eligible files selected: {len(eligible)}")
    print("Individual review prompts: none")
    print("Populated and ambiguous Notes sections: excluded")

    if not eligible:
        print("\nNo eligible files were selected. Nothing was modified.")
        write_report(
            items,
            state,
            "No eligible files selected; no question Markdown files were modified.",
        )
        print(f"Report: {relative_path(REPORT_PATH)}")
        return

    # Establish and verify the complete backup before any modification.
    try:
        backup_path = create_verified_backup()
    except Exception as exc:
        print(f"\nAutomatic repair aborted: {exc}")
        write_report(
            items,
            state,
            f"Automatic repair aborted before modification because backup creation or verification failed: {exc}",
        )
        print(f"Report: {relative_path(REPORT_PATH)}")
        return

    run_id = datetime.now().astimezone().isoformat(timespec="microseconds")
    mode_name = "automatic sample" if limit is not None else "automatic global"
    state.setdefault("repair_runs", {})
    state["latest_repair_run_id"] = run_id
    state["repair_runs"][run_id] = {
        "mode": mode_name,
        "started_at": timestamp(),
        "selected_count": len(eligible),
        "repaired_files": [],
        "backup_path": relative_path(backup_path),
    }
    save_state(state)

    repaired_count = 0
    errors = []
    for index, item in enumerate(eligible, start=1):
        print("\n" + "-" * 76)
        print(f"File {index} of {len(eligible)}")
        print(f"Path: {item['path']}")

        try:
            repaired_hash = apply_one_repair(
                item,
                state,
                backup_path,
                run_id=run_id,
            )
            repaired_count += 1
            state["repair_runs"][run_id]["repaired_files"].append(item["path"])
            save_state(state)
            print("Result: repaired and verified")
            print(f"New SHA-256: {repaired_hash[:16]}...")

        except Exception as exc:
            message = f"{item['path']}: {exc}"
            errors.append(message)
            print(f"\nREPAIR FAILED: {exc}")
            print("The automatic run will stop here.")
            break

    # Rescan the repository so the report reflects the actual state.
    refreshed_items = [
        inspect_file(file_path)
        for file_path in sorted(QUESTIONS_DIR.rglob("*.md"))
    ]

    summary = [
        f"Mode: {mode_label}",
        f"Files selected: {len(eligible)}",
        f"Repairs applied and verified: {repaired_count}",
        f"Errors: {len(errors)}",
        f"Verified full-directory backup: {relative_path(backup_path)}",
    ]

    if errors:
        summary.extend(["", "Issues:"])
        summary.extend(f"- {error}" for error in errors)
    elif repaired_count == len(eligible):
        summary.append("All selected eligible repairs completed successfully.")
    else:
        summary.append("The run ended before all selected repairs were completed.")

    write_report(
        refreshed_items,
        state,
        "\n".join(summary),
    )

    print("\n" + "=" * 76)
    print("AUTOMATIC REPAIR SUMMARY")
    print("=" * 76)
    print(f"Files selected: {len(eligible)}")
    print(f"Repairs applied and verified: {repaired_count}")
    print(f"Errors: {len(errors)}")
    print(f"Verified backup: {relative_path(backup_path)}")
    print(f"Report: {relative_path(REPORT_PATH)}")

    if errors:
        print("\nThe run stopped after the first error. Review the report before retrying.")
    elif repaired_count == len(eligible):
        print("\nAll selected eligible repairs were completed and verified.")


# ============================================================
# INTEGRATED REVIEW AND REPAIR
# ============================================================

def review_and_apply(items, state, show_diff=False, limit=None):
    """
    Review files individually and apply each A decision immediately.
    """

    eligible = [
        item for item in items
        if item["status"] == "Eligible"
    ]

    if not eligible:
        print("\nNo eligible empty Notes sections were found.")
        return

    print("\nInteractive Notes-section review and repair")
    print("--------------------------------------------")
    print(f"Eligible files: {len(eligible)}")

    if limit is not None:
        print(f"Successful repair limit: {limit}")

    print("\nDECISION KEY")
    print("------------")
    print("A = Approve and immediately apply the repair")
    print("M = Flag for manual review; leave file unchanged")
    print("S = Skip for now; leave file unchanged")
    print("O = Open the original file for inspection")
    print("Q = Quit the session")
    print("\nThe original file is not changed until you select A.")

    backup_path = None
    repaired_count = 0
    manual_count = 0
    skipped_count = 0
    errors = []
    run_id = datetime.now().astimezone().isoformat(timespec="microseconds")
    state.setdefault("repair_runs", {})
    state["latest_repair_run_id"] = run_id
    state["repair_runs"][run_id] = {
        "mode": "interactive review",
        "started_at": timestamp(),
        "selected_count": len(eligible),
        "repaired_files": [],
    }
    save_state(state)


    for index, item in enumerate(eligible, start=1):

        if limit is not None and repaired_count >= limit:
            print(
                f"\nThe limit of {limit} successful repairs has been reached."
            )
            break

        path = REPO_ROOT / item["path"]

        print("\n" + "=" * 76)
        print(f"File {index} of {len(eligible)}")
        print(f"Path: {item['path']}")
        print("=" * 76)

        # Re-read the file before presenting it.
        text, raw, current_hash, error = read_file(path)

        if error:
            print(f"Read error: {error}")
            errors.append(f"{item['path']}: {error}")
            continue

        if current_hash != item["sha256"]:
            print("File changed since the scan. Skipping safely.")
            errors.append(
                f"{item['path']}: changed since scan."
            )
            continue

        try:
            proposed_text = make_proposed_text(text)

        except ValueError as exc:
            print(f"Cannot prepare proposed version: {exc}")
            errors.append(f"{item['path']}: {exc}")
            continue

        print("\nPROPOSED CHANGE")
        print("---------------")
        print(f"Replace the empty multiline Notes section with:")
        print(f"\n{STANDARD_EMPTY}\n")

        diff_process = None
        temporary_path = None

        if show_diff:
            diff_process, temporary_path = open_diff(
                path,
                proposed_text,
            )

            if diff_process is None:
                print(
                    "Comparison unavailable. You may inspect "
                    "the original file manually."
                )

        while True:
            try:
                choice = input(
                    "\nYour decision [A/M/S/O/Q]: "
                ).strip().upper()

            except (EOFError, KeyboardInterrupt):
                choice = "Q"
                print()

            if choice == "O":
                open_file_and_wait(path, "original file")
                continue

            if choice in {"A", "M", "S", "Q"}:
                break

            print("Invalid choice. Enter A, M, S, O, or Q.")

        if choice == "Q":
            wait_for_comparison_close(
                diff_process,
                temporary_path,
            )
            print("\nReview session stopped.")
            break

        if choice == "M":
            record_decision(
                state,
                item,
                "manual_review",
                "manual_review",
            )

            manual_count += 1
            print("Flagged for manual review. File unchanged.")

        elif choice == "S":
            record_decision(
                state,
                item,
                "pending",
                "skipped",
            )

            skipped_count += 1
            print("Skipped. File unchanged.")

        elif choice == "A":

            # Create the full backup only when the first actual
            # modification is about to occur.
            if backup_path is None:
                try:
                    backup_path = create_verified_backup()

                except Exception as exc:
                    print(f"\nRepair session aborted: {exc}")
                    errors.append(f"Backup failure: {exc}")

                    wait_for_comparison_close(
                        diff_process,
                        temporary_path,
                    )
                    break

            try:
                repaired_hash = apply_one_repair(
                    item,
                    state,
                    backup_path,
                    run_id=run_id,
                )

                repaired_count += 1
                state["repair_runs"][run_id]["repaired_files"].append(item["path"])
                save_state(state)

                print("\nREPAIR SUCCESSFUL AND VERIFIED")
                print(f"File: {item['path']}")
                print(f"New SHA-256: {repaired_hash[:16]}...")

            except Exception as exc:
                print(f"\nREPAIR FAILED: {exc}")
                errors.append(f"{item['path']}: {exc}")

        # Close the comparison before opening the repaired original.
        # The CLI --wait process lets us detect when its tab is closed.
        wait_for_comparison_close(
            diff_process,
            temporary_path,
        )

        # After a successful repair, open the actual Markdown file.
        # Wait for the user to close it before continuing to the next
        # question, so editor tabs do not accumulate.
        if (
            choice == "A"
            and state["files"].get(item["path"], {}).get("decision") == "applied"
        ):
            open_file_and_wait(path, "repaired original file")

        # Refresh the report after every decision.
        refreshed_items = [
            inspect_file(file_path)
            for file_path in sorted(QUESTIONS_DIR.rglob("*.md"))
        ]

        write_report(
            refreshed_items,
            state,
            (
                f"Repairs applied and verified: {repaired_count}\n"
                f"Flagged for manual review: {manual_count}\n"
                f"Skipped: {skipped_count}\n"
                f"Errors: {len(errors)}"
            ),
        )

    # Final scan and report.
    refreshed_items = [
        inspect_file(file_path)
        for file_path in sorted(QUESTIONS_DIR.rglob("*.md"))
    ]

    summary = [
        f"Repairs applied and verified: {repaired_count}",
        f"Flagged for manual review: {manual_count}",
        f"Skipped: {skipped_count}",
        f"Errors: {len(errors)}",
    ]

    if backup_path is not None:
        summary.append(
            f"Verified backup: {relative_path(backup_path)}"
        )

    if errors:
        summary.append("")
        summary.append("Issues:")
        summary.extend(f"- {error}" for error in errors)

    write_report(
        refreshed_items,
        state,
        "\n".join(summary),
    )

    print("\n" + "=" * 76)
    print("REVIEW AND REPAIR SESSION COMPLETE")
    print("=" * 76)
    print(f"Repairs applied and verified: {repaired_count}")
    print(f"Manual review flags: {manual_count}")
    print(f"Skipped: {skipped_count}")
    print(f"Errors: {len(errors)}")

    if backup_path is not None:
        print(f"Backup: {relative_path(backup_path)}")

    print(f"Report: {relative_path(REPORT_PATH)}")


# ============================================================
# UNDO
# ============================================================

def undo_repair(state, requested_path=None):
    """Restore the exact original contents of one verified repair."""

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
    backup_relative_path = Path(target_path).relative_to("questions")
    backup_file = backup_root / backup_relative_path

    if not backup_file.is_file():
        raise RuntimeError(
            f"Original backup file not found: {backup_file}"
        )

    current_bytes = path.read_bytes()
    current_hash = sha256_bytes(current_bytes)

    if current_hash != record.get("repaired_sha256"):
        raise RuntimeError(
            "Undo refused: the file has changed since repair."
        )

    original_bytes = backup_file.read_bytes()

    if sha256_bytes(original_bytes) != record.get("original_sha256"):
        raise RuntimeError(
            "Undo refused: backup does not match recorded original."
        )

    print("\nFile selected for undo:")
    print(target_path)

    confirmation = input(
        "\nRestore its exact pre-repair contents? Type YES: "
    ).strip()

    if confirmation != "YES":
        print("Undo cancelled.")
        return

    # Make a fresh full backup before undoing.
    undo_backup = create_verified_backup()

    original_mode = stat.S_IMODE(path.stat().st_mode)

    write_bytes_atomic(
        path,
        original_bytes,
        original_mode=original_mode,
    )

    restored_hash = sha256_bytes(path.read_bytes())

    if restored_hash != record["original_sha256"]:
        raise RuntimeError(
            "Undo verification failed. Preserve both backups."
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

    refreshed_items = [
        inspect_file(file_path)
        for file_path in sorted(QUESTIONS_DIR.rglob("*.md"))
    ]

    write_report(
        refreshed_items,
        state,
        (
            f"Undo successfully verified: {target_path}\n"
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
            "Preview, review, or automatically repair empty Mahavedalla Notes sections."
        )
    )

    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--review-apply",
        action="store_true",
        help="Review eligible files individually and apply A decisions immediately.",
    )
    mode_group.add_argument(
        "--apply",
        action="store_true",
        help="Automatically repair every eligible file without individual review.",
    )
    mode_group.add_argument(
        "--apply-sample",
        type=int,
        metavar="N",
        help="Automatically repair at most N eligible files without individual review.",
    )

    parser.add_argument(
        "--diff",
        action="store_true",
        help="Open a side-by-side comparison during interactive review.",
    )

    parser.add_argument(
        "--limit",
        type=int,
        help="Maximum number of successful repairs in interactive review mode.",
    )

    parser.add_argument(
        "--undo",
        nargs="?",
        const="__LATEST__",
        metavar="PATH",
        help="Undo the latest repair or a specified repaired file.",
    )

    args = parser.parse_args()

    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1.")

    if args.apply_sample is not None and args.apply_sample < 1:
        parser.error("--apply-sample must be at least 1.")

    if args.diff and not args.review_apply:
        parser.error("--diff requires --review-apply.")

    if args.limit is not None and not args.review_apply:
        parser.error("--limit requires --review-apply.")

    if args.undo is not None and (
        args.review_apply or args.apply or args.apply_sample is not None
    ):
        parser.error("--undo cannot be combined with a repair mode.")

    if not QUESTIONS_DIR.is_dir():
        raise SystemExit(
            f"Questions directory not found: {QUESTIONS_DIR}"
        )

    try:
        state = load_state()

    except RuntimeError as exc:
        raise SystemExit(str(exc))

    # Undo operation.
    if args.undo is not None:
        requested_path = (
            None if args.undo == "__LATEST__"
            else args.undo
        )

        undo_repair(state, requested_path)
        return

    # Initial scan.
    print("Scanning question Markdown files...")

    paths = sorted(QUESTIONS_DIR.rglob("*.md"))

    items = [
        inspect_file(path)
        for path in paths
    ]

    # Automatic global application or automatic sample.
    if args.apply or args.apply_sample is not None:
        apply_automatically(
            items,
            state,
            limit=args.apply_sample,
        )
        return

    # Interactive review and repair.
    if args.review_apply:
        review_and_apply(
            items,
            state,
            show_diff=args.diff,
            limit=args.limit,
        )
        return

    # Default: read-only preview.
    write_report(items, state)

    eligible = sum(
        item["status"] == "Eligible"
        for item in items
    )

    already_standard = sum(
        item["status"] == "Already standard"
        for item in items
    )

    populated = sum(
        item["status"] == "Populated Notes preserved"
        for item in items
    )

    print("\nNotes-section audit complete.")
    print(f"Markdown files inspected: {len(items)}")
    print(f"Eligible empty Notes sections: {eligible}")
    print(f"Already standard: {already_standard}")
    print(f"Populated Notes preserved: {populated}")
    print(f"Report: {relative_path(REPORT_PATH)}")
    print("\nNo question Markdown files were modified.")


if __name__ == "__main__":
    main()
