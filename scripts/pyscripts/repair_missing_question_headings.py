
from pathlib import Path
import csv
import argparse

# --------------------------------------------------
# Paths
# --------------------------------------------------

ROOT = Path(__file__).resolve().parents[2]
QUESTIONS_DIR = ROOT / "questions"
REPORT_DIR = ROOT / "scripts" / "md"
REPORT_FILE = REPORT_DIR / "missing_question_heading_repair_report.csv"


# --------------------------------------------------
# Helpers
# --------------------------------------------------

def extract_front_matter(lines):
    """
    Return the front matter lines and closing delimiter index.
    Front matter is not otherwise inspected.
    """
    if not lines or lines[0].strip() != "---":
        return None, None

    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return lines[1:index], index

    return None, None


def extract_question(front_matter):
    """
    Extract a single-line Question: value conservatively.
    """
    for line in front_matter:
        if line.startswith("Question:"):
            question = line[len("Question:"):].strip()

            if not question:
                return None

            # Remove simple enclosing quotes, if present.
            if (
                len(question) >= 2
                and question[0] == question[-1]
                and question[0] in ("'", '"')
            ):
                question = question[1:-1]

            return question.strip() or None

    return None


def classify_file(lines):
    """
    Classify a file without changing its contents.
    """
    front_matter, closing_index = extract_front_matter(lines)

    if front_matter is None:
        return "SKIP - front matter unavailable", None, None

    question = extract_question(front_matter)

    if question is None:
        return "SKIP - Question field unavailable", None, closing_index

    body_lines = lines[closing_index + 1:]
    body_text = "".join(body_lines)

    expected_heading = f"# {question}"

    # --------------------------------------------------
    # Existing standard heading
    # --------------------------------------------------

    if any(line.strip() == expected_heading for line in body_lines):
        return "SKIP - heading already present", question, closing_index

    # --------------------------------------------------
    # Question text already somewhere in body
    # --------------------------------------------------

    if question in body_text:
        return (
            "REVIEW - question text already in body",
            question,
            closing_index
        )

    # --------------------------------------------------
    # Eligible for additive repair
    # --------------------------------------------------

    return "ELIGIBLE - heading can be added", question, closing_index


def add_heading(text, closing_index, question):
    """
    Add a question heading immediately after the front matter.
    Preserve all existing content.
    """
    lines = text.splitlines(keepends=True)

    # Ensure the closing delimiter has a line ending.
    if not lines[closing_index].endswith(("\n", "\r")):
        lines[closing_index] += "\n"

    insertion = f"# {question}\n\n"

    lines.insert(closing_index + 1, insertion)

    return "".join(lines)


# --------------------------------------------------
# Main
# --------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Safely identify and optionally repair missing question headings."
    )

    group = parser.add_mutually_exclusive_group()

    group.add_argument(
        "--apply",
        action="store_true",
        help="Apply repairs to all eligible files."
    )

    group.add_argument(
        "--apply-sample",
        type=int,
        metavar="N",
        help="Apply repairs to the first N eligible files."
    )

    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    markdown_files = sorted(
        path for path in QUESTIONS_DIR.rglob("*")
        if path.is_file() and path.suffix.lower() == ".md"
    )

    records = []
    eligible = []

    # --------------------------------------------------
    # Scan
    # --------------------------------------------------

    for path in markdown_files:
        try:
            text = path.read_text(encoding="utf-8")
        except Exception as error:
            records.append({
                "File": path.relative_to(ROOT).as_posix(),
                "Classification": f"SKIP - read error: {error}",
                "Question": "",
                "Action": "None",
            })
            continue

        lines = text.splitlines(keepends=True)

        classification, question, closing_index = classify_file(lines)

        record = {
            "File": path.relative_to(ROOT).as_posix(),
            "Classification": classification,
            "Question": question or "",
            "Action": "None",
        }

        if classification == "ELIGIBLE - heading can be added":
            eligible.append((path, text, closing_index, question, record))

        records.append(record)

    # --------------------------------------------------
    # Determine application scope
    # --------------------------------------------------

    if args.apply:
        selected = eligible

    elif args.apply_sample is not None:
        if args.apply_sample < 0:
            parser.error("--apply-sample must be zero or greater")

        selected = eligible[:args.apply_sample]

    else:
        selected = []

    # --------------------------------------------------
    # Apply repairs
    # --------------------------------------------------

    repaired = 0

    for path, text, closing_index, question, record in selected:
        new_text = add_heading(text, closing_index, question)

        path.write_text(new_text, encoding="utf-8")

        record["Action"] = "Heading inserted"
        repaired += 1

    # --------------------------------------------------
    # Write report
    # --------------------------------------------------

    with REPORT_FILE.open("w", newline="", encoding="utf-8") as csvfile:
        fieldnames = ["File", "Classification", "Question", "Action"]

        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(records)

    # --------------------------------------------------
    # Summary
    # --------------------------------------------------

    counts = {}

    for record in records:
        classification = record["Classification"]
        counts[classification] = counts.get(classification, 0) + 1

    print("Question heading repair scan complete.")
    print(f"Markdown files found: {len(markdown_files)}")
    print(f"Eligible for repair: {len(eligible)}")
    print(f"Files repaired: {repaired}")
    print()

    for classification, count in counts.items():
        print(f"{classification}: {count}")

    print()
    print(f"Report saved to: {REPORT_FILE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
