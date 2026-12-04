from pathlib import Path
from datetime import datetime
import argparse
import csv
import hashlib
import shutil
import sys

ROOT = Path(__file__).resolve().parents[2]
QUESTIONS_DIR = ROOT / "questions"
REPORT_DIR = ROOT / "scripts" / "md"
REPORT_FILE = REPORT_DIR / "missing_question_heading_repair_report.csv"
BACKUP_DIR = ROOT / "backups"


def extract_front_matter(lines):
    if not lines or lines[0].strip() != "---":
        return None, None

    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return lines[1:index], index

    return None, None


def extract_question(front_matter):
    matches = [
        line for line in front_matter
        if line.startswith("Question:")
    ]

    if len(matches) != 1:
        return None

    value = matches[0][len("Question:"):].strip()

    if not value or value in ("|", ">", "|-", ">-", "|+", ">+"):
        return None

    if (
        len(value) >= 2
        and value[0] == value[-1]
        and value[0] in ("'", '"')
    ):
        value = value[1:-1]

    return value.strip() or None


def classify_file(lines):
    front_matter, closing_index = extract_front_matter(lines)

    if front_matter is None:
        return "SKIP - front matter unavailable", None, None

    question = extract_question(front_matter)

    if question is None:
        return "SKIP - Question field unavailable or ambiguous", None, closing_index

    body_lines = lines[closing_index + 1:]
    body_text = "".join(body_lines)

    expected_heading = f"# {question}"

    # Exact question heading already exists.
    if any(line.strip() == expected_heading for line in body_lines):
        return "SKIP - heading already present", question, closing_index

    # Any other level-one heading is flagged for manual review.
    for line in body_lines:
        stripped = line.strip()

        if stripped.startswith("# "):
            return "SKIP - nonmatching question heading found", question, closing_index

    # The question text occurs in the body, but not as a heading.
    if question in body_text:
        return "REVIEW - question text already in body", question, closing_index

    return "ELIGIBLE - heading can be added", question, closing_index


def add_heading(text, closing_index, question):
    lines = text.splitlines(keepends=True)

    # Preserve the file's existing newline convention.
    newline = "\r\n" if "\r\n" in text else "\n"

    # Ensure the closing YAML delimiter ends with a newline.
    if not lines[closing_index].endswith(("\n", "\r")):
        lines[closing_index] += newline

    # Check whether the original body already begins with a blank line.
    body_lines = lines[closing_index + 1:]
    body_starts_with_blank = (
        bool(body_lines) and not body_lines[0].strip()
    )

    # Insert one blank line before the heading.
    # Preserve an existing blank line after the heading, if present.
    insertion = [
        newline,
        f"# {question}{newline}",
    ]

    if not body_starts_with_blank:
        insertion.append(newline)

    lines[closing_index + 1:closing_index + 1] = insertion

    return "".join(lines)


def sha256_file(path):
    digest = hashlib.sha256()

    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)

    return digest.hexdigest()


def create_and_verify_backup():
    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    backup_path = BACKUP_DIR / f"questions_backup_{timestamp}"

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)

    if backup_path.exists():
        raise RuntimeError(f"Backup destination already exists: {backup_path}")

    print("Creating complete questions-folder backup...")

    shutil.copytree(QUESTIONS_DIR, backup_path / "questions")

    source_files = sorted(
        path.relative_to(QUESTIONS_DIR)
        for path in QUESTIONS_DIR.rglob("*")
        if path.is_file()
    )

    backup_questions = backup_path / "questions"

    backup_files = sorted(
        path.relative_to(backup_questions)
        for path in backup_questions.rglob("*")
        if path.is_file()
    )

    if source_files != backup_files:
        raise RuntimeError("Backup verification failed: file lists differ.")

    for relative_path in source_files:
        original = QUESTIONS_DIR / relative_path
        copied = backup_questions / relative_path

        if sha256_file(original) != sha256_file(copied):
            raise RuntimeError(
                f"Backup verification failed: content differs for {relative_path}"
            )

    print(f"Backup verified: {backup_path.relative_to(ROOT)}")
    print(f"Files backed up: {len(source_files)}")

    return backup_path


def read_text_preserving_newlines(path):
    with path.open("r", encoding="utf-8", newline="") as file:
        return file.read()


def write_text_preserving_newlines(path, text):
    with path.open("w", encoding="utf-8", newline="") as file:
        file.write(text)


def main():
    parser = argparse.ArgumentParser(
        description="Audit and repair missing question headings."
    )

    group = parser.add_mutually_exclusive_group()

    group.add_argument(
        "--apply",
        action="store_true",
        help="Repair all currently eligible files after creating a verified backup."
    )

    group.add_argument(
        "--apply-sample",
        type=int,
        metavar="N",
        help="Repair the first N eligible files after creating a verified backup."
    )

    args = parser.parse_args()

    if args.apply_sample is not None and args.apply_sample < 0:
        parser.error("--apply-sample must be zero or greater.")

    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    markdown_files = sorted(
        path for path in QUESTIONS_DIR.rglob("*")
        if path.is_file() and path.suffix.lower() == ".md"
    )

    records = []
    eligible = []

    for path in markdown_files:
        relative_path = path.relative_to(ROOT).as_posix()

        try:
            text = read_text_preserving_newlines(path)
        except Exception as error:
            records.append({
                "File": relative_path,
                "Classification": "ERROR - file could not be read",
                "Question": "",
                "Action": str(error),
            })
            continue

        lines = text.splitlines(keepends=True)
        classification, question, closing_index = classify_file(lines)

        record = {
            "File": relative_path,
            "Classification": classification,
            "Question": question or "",
            "Action": "None",
        }

        records.append(record)

        if classification == "ELIGIBLE - heading can be added":
            eligible.append((path, text, closing_index, question, record))

    # Select files for repair.
    if args.apply:
        selected = eligible
    elif args.apply_sample is not None:
        selected = eligible[:args.apply_sample]
    else:
        selected = []

    # Create and verify the full backup before any repairs.
    if selected:
        try:
            backup_path = create_and_verify_backup()
        except Exception as error:
            print(f"\nERROR: {error}")
            print("No question files have been modified.")
            sys.exit(1)

        repaired = 0

        for path, text, closing_index, question, record in selected:
            try:
                new_text = add_heading(text, closing_index, question)
                write_text_preserving_newlines(path, new_text)
                record["Action"] = "Heading inserted"
                repaired += 1
            except Exception as error:
                record["Action"] = f"ERROR - {error}"

        print(f"\nBackup location: {backup_path.relative_to(ROOT)}")
    else:
        repaired = 0

    # Write the CSV report.
    fieldnames = ["File", "Classification", "Question", "Action"]

    with REPORT_FILE.open("w", encoding="utf-8-sig", newline="") as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(records)

    # Print summary.
    counts = {}

    for record in records:
        classification = record["Classification"]
        counts[classification] = counts.get(classification, 0) + 1

    print("\nQuestion heading repair scan complete.")
    print(f"Markdown files found: {len(markdown_files)}")
    print(f"Eligible for repair: {len(eligible)}")
    print(f"Files repaired: {repaired}")
    print("\nClassification summary:")

    for classification, count in sorted(counts.items()):
        print(f"{classification}: {count}")

    print(f"\nReport written to: {REPORT_FILE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()