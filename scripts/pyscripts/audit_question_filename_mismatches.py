
from pathlib import Path
import re
import unicodedata
from datetime import datetime


ROOT = Path(__file__).resolve().parents[2]
QUESTIONS_DIR = ROOT / "questions"
REPORT_DIR = ROOT / "scripts" / "md"
REPORT_FILE = REPORT_DIR / "question_filename_mismatch_report.md"


def normalize_question(question):
    """Convert a Question value into its expected filename."""
    text = unicodedata.normalize("NFKD", question)
    text = "".join(
        character for character in text
        if not unicodedata.combining(character)
    )

    text = text.lower()

    # Remove punctuation and special characters.
    text = re.sub(r"[^a-z0-9\s]", "", text)

    # Replace spaces and repeated whitespace with hyphens.
    text = re.sub(r"\s+", "-", text.strip())

    # Remove any accidental repeated hyphens.
    text = re.sub(r"-+", "-", text)

    return text + ".md"


def extract_question(path):
    """Read the YAML Question field without modifying the file."""
    try:
        text = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError) as error:
        return None, f"File could not be read: {error}"

    lines = text.splitlines()

    if not lines or lines[0].strip() != "---":
        return None, "Front matter unavailable"

    try:
        closing_index = next(
            index for index in range(1, len(lines))
            if lines[index].strip() == "---"
        )
    except StopIteration:
        return None, "Closing front matter delimiter unavailable"

    question_lines = [
        line for line in lines[1:closing_index]
        if re.match(r"^Question\s*:", line)
    ]

    if len(question_lines) == 0:
        return None, "Question field unavailable"

    if len(question_lines) > 1:
        return None, "Question field ambiguous (duplicate fields)"

    value = re.sub(r"^Question\s*:\s*", "", question_lines[0])

    if not value.strip():
        return None, "Question field is blank"

    # Remove matching outer quotation marks.
    value = value.strip()

    if (
        len(value) >= 2
        and value[0] == value[-1]
        and value[0] in ("'", '"')
    ):
        quote = value[0]
        value = value[1:-1]

        if quote == "'":
            value = value.replace("''", "'")

    # Block-style YAML values need manual review.
    if value in ("|", ">", "|-", ">-", "|+", ">+"):
        return None, "Question uses a multiline YAML value"

    return value, None


def main():
    if not QUESTIONS_DIR.is_dir():
        raise SystemExit(
            f"Questions directory not found: {QUESTIONS_DIR}"
        )

    markdown_files = sorted(QUESTIONS_DIR.rglob("*.md"))

    matching = []
    mismatches = []
    skipped = []

    for path in markdown_files:
        question, error = extract_question(path)
        relative_path = path.relative_to(ROOT).as_posix()

        if error:
            skipped.append((relative_path, error))
            continue

        expected_filename = normalize_question(question)
        actual_filename = path.name

        if actual_filename == expected_filename:
            matching.append(relative_path)
        else:
            mismatches.append((
                relative_path,
                expected_filename,
                question
            ))

    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    report = [
        "# Question Filename Mismatch Audit",
        "",
        "This report compares each Markdown filename with the expected "
        "filename derived from its YAML `Question` field.",
        "",
        "**This audit is read-only. No question files were modified or renamed.**",
        "",
        f"Audit date: {datetime.now().strftime('%m-%d-%Y %H:%M:%S')}",
        "",
        "## Summary",
        "",
        f"- Markdown files found: {len(markdown_files)}",
        f"- Matching filenames: {len(matching)}",
        f"- Filename mismatches: {len(mismatches)}",
        f"- Files requiring review: {len(skipped)}",
        "",
        "## Filename Mismatches",
        "",
    ]

    if mismatches:
        for actual, expected, question in mismatches:
            report.extend([
                f"### `{actual}`",
                "",
                f"- Expected filename: `{expected}`",
                f"- YAML Question: {question}",
                "",
            ])
    else:
        report.append("No filename mismatches found.")
        report.append("")

    report.extend([
        "## Files Requiring Review",
        "",
    ])

    if skipped:
        for path, reason in skipped:
            report.append(f"- `{path}` — {reason}")
    else:
        report.append("No files require review.")

    report.append("")

    REPORT_FILE.write_text(
        "\n".join(report),
        encoding="utf-8"
    )

    print("Question filename audit complete.")
    print(f"Markdown files found: {len(markdown_files)}")
    print(f"Matching filenames: {len(matching)}")
    print(f"Filename mismatches: {len(mismatches)}")
    print(f"Files requiring review: {len(skipped)}")
    print(f"Report: {REPORT_FILE.relative_to(ROOT)}")
    print("No question files were modified.")


if __name__ == "__main__":
    main()
