
from pathlib import Path
from datetime import datetime
import re
import unicodedata


ROOT = Path(__file__).resolve().parents[2]
QUESTIONS_DIR = ROOT / "questions"
REPORT_PATH = ROOT / "scripts" / "md" / "audit_repository_formatting_report.md"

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

REQUIRED_NONBLANK_FIELDS = [
    "Question",
    "Category",
    "Date Entered",
    "Last Revised",
    "Review Status",
    "Draft",
]

DATE_FIELDS = ["Date Entered", "Last Revised"]

FIELD_PATTERN = re.compile(
    r"^([A-Za-z][A-Za-z0-9 _-]*):(?:[ \t]*(.*))?$"
)


def add_issue(issues, category, severity, message):
    issues.append({
        "category": category,
        "severity": severity,
        "message": message,
    })


def normalize_scalar(value):
    """Remove simple YAML quoting for comparison purposes."""
    value = value.strip()

    if (
        len(value) >= 2
        and value[0] == value[-1]
        and value[0] in ("'", '"')
    ):
        value = value[1:-1]

    return value


def normalize_filename_from_question(question):
    """
    Produce a comparison filename from a question.

    This is used only to identify possible discrepancies.
    It is never used to determine an automatic repair.
    """
    stem = unicodedata.normalize("NFKD", question)
    stem = "".join(
        char for char in stem
        if not unicodedata.combining(char)
    )

    stem = stem.replace("'", "").replace("’", "")
    stem = stem.lower()
    stem = re.sub(r"[\s_]+", "-", stem)
    stem = re.sub(r"[^a-z0-9-]", "", stem)
    stem = re.sub(r"-+", "-", stem)
    stem = stem.strip("-")

    if not stem:
        return None

    return f"{stem}.md"


def inspect_front_matter(lines, issues):
    """Inspect front matter and return its values and closing position."""
    values = {}
    field_order = []

    if not lines or lines[0].strip() != "---":
        add_issue(
            issues,
            "Front matter",
            "OBJECTIVE",
            "Missing opening YAML delimiter at the beginning of the file.",
        )
        return values, None

    closing_index = None

    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            closing_index = index
            break

    if closing_index is None:
        add_issue(
            issues,
            "Front matter",
            "OBJECTIVE",
            "Missing closing YAML delimiter.",
        )
        return values, None

    for line_number, line in enumerate(lines[1:closing_index], start=2):
        if not line.strip() or line.lstrip().startswith("#"):
            continue

        match = FIELD_PATTERN.match(line)

        if not match:
            # Indented YAML continuation lines are not treated as
            # independent metadata fields.
            if line.startswith((" ", "\t", "- ")):
                continue

            add_issue(
                issues,
                "Front matter",
                "REVIEW",
                f"Unrecognized front matter line {line_number}: {line!r}",
            )
            continue

        field = match.group(1).strip()
        value = match.group(2) or ""

        field_order.append(field)

        if field in values:
            add_issue(
                issues,
                "Front matter",
                "OBJECTIVE",
                f"Duplicate metadata field: {field}.",
            )
        else:
            values[field] = normalize_scalar(value)

        if field not in STANDARD_FIELDS:
            add_issue(
                issues,
                "Front matter",
                "OBJECTIVE",
                f"Unexpected metadata field: {field}.",
            )

    for field in STANDARD_FIELDS:
        if field not in values:
            add_issue(
                issues,
                "Front matter",
                "OBJECTIVE",
                f"Missing standard metadata field: {field}.",
            )

    known_order = [
        field for field in field_order
        if field in STANDARD_FIELDS
    ]

    expected_present_order = [
        field for field in STANDARD_FIELDS
        if field in known_order
    ]

    if known_order != expected_present_order:
        add_issue(
            issues,
            "Front matter",
            "OBJECTIVE",
            "Standard metadata fields are not in the prescribed order.",
        )

    for field in REQUIRED_NONBLANK_FIELDS:
        if field in values and not values[field]:
            add_issue(
                issues,
                "Metadata values",
                "REVIEW",
                f"Required metadata field is blank: {field}.",
            )

    for field in DATE_FIELDS:
        if field not in values or not values[field]:
            continue

        value = values[field]

        try:
            if not re.fullmatch(r"\d{2}-\d{2}-\d{4}", value):
                raise ValueError

            datetime.strptime(value, "%m-%d-%Y")

        except ValueError:
            add_issue(
                issues,
                "Metadata values",
                "OBJECTIVE",
                f"{field} is not a valid MM-DD-YYYY date: {value!r}.",
            )

    if "Draft" in values:
        if values["Draft"].lower() not in ("true", "false"):
            add_issue(
                issues,
                "Metadata values",
                "OBJECTIVE",
                f"Draft must be true or false, not {values['Draft']!r}.",
            )

    return values, closing_index


def inspect_trailing_whitespace(lines, issues):
    """Flag every line ending in one or more spaces or tabs."""
    for line_number, line in enumerate(lines, start=1):
        if re.search(r"[ \t]+$", line):
            add_issue(
                issues,
                "Whitespace",
                "OBJECTIVE",
                f"Trailing whitespace on line {line_number}.",
            )


def inspect_body(lines, body_start, values, issues):
    """Inspect the body structure without examining bibliography or notes content."""
    if body_start is None:
        add_issue(
            issues,
            "Body structure",
            "OBJECTIVE",
            "Body could not be reliably inspected because front matter is incomplete.",
        )
        return

    body = lines[body_start:]

    if not body or not any(line.strip() for line in body):
        add_issue(
            issues,
            "Body structure",
            "OBJECTIVE",
            "Body is empty.",
        )
        return

    nonblank_indices = [
        index for index, line in enumerate(body)
        if line.strip()
    ]

    first_index = nonblank_indices[0]
    first_line = body[first_index]

    heading_text = None

    if not first_line.startswith("# ") or first_line.startswith("## "):
        add_issue(
            issues,
            "Body structure",
            "OBJECTIVE",
            "The first nonblank body line is not a level-one question heading.",
        )
    else:
        heading_text = first_line[2:].strip()

        # The standard scaffold has exactly one blank line between
        # the closing YAML delimiter and the question heading.
        if first_index != 1 or not body or body[0] != "":
            add_issue(
                issues,
                "Body structure",
                "OBJECTIVE",
                "The question heading must be preceded by exactly one blank line after the closing YAML delimiter.",
            )

        if first_index + 1 >= len(body) or body[first_index + 1] != "":
            add_issue(
                issues,
                "Body structure",
                "OBJECTIVE",
                "The question heading is not followed by exactly a blank line.",
            )

    question = values.get("Question")

    if heading_text is not None and question:
        if heading_text != question:
            add_issue(
                issues,
                "Body and metadata",
                "REVIEW",
                "The level-one heading differs from the YAML Question value.",
            )

    h1_indices = [
        index for index, line in enumerate(body)
        if line.startswith("# ") and not line.startswith("## ")
    ]

    if len(h1_indices) > 1:
        add_issue(
            issues,
            "Body structure",
            "OBJECTIVE",
            f"Multiple level-one headings found ({len(h1_indices)}).",
        )

    bibliography_indices = [
        index for index, line in enumerate(body)
        if line.strip() == "## Bibliography"
    ]

    if not bibliography_indices:
        add_issue(
            issues,
            "Body structure",
            "OBJECTIVE",
            "Missing exact '## Bibliography' heading.",
        )
    else:
        if len(bibliography_indices) > 1:
            add_issue(
                issues,
                "Body structure",
                "OBJECTIVE",
                "Multiple exact Bibliography headings found.",
            )

        bibliography_index = bibliography_indices[0]

        if (
            bibliography_index == 0
            or body[bibliography_index - 1] != ""
        ):
            add_issue(
                issues,
                "Body structure",
                "OBJECTIVE",
                "Bibliography heading is not preceded by a blank line.",
            )

        if (
            bibliography_index + 1 >= len(body)
            or body[bibliography_index + 1] != ""
        ):
            add_issue(
                issues,
                "Body structure",
                "OBJECTIVE",
                "Bibliography heading is not followed by a blank line.",
            )

    opener_indices = [
        index for index, line in enumerate(body)
        if line.startswith("<!--")
    ]

    exact_opener_indices = [
        index for index, line in enumerate(body)
        if line == "<!--"
    ]

    if not exact_opener_indices:
        add_issue(
            issues,
            "Body structure",
            "OBJECTIVE",
            "Missing exact comment opener '<!--'.",
        )

    if len(opener_indices) > 1:
        add_issue(
            issues,
            "Body structure",
            "OBJECTIVE",
            "Multiple comment-opening markers found.",
        )

    if opener_indices and not exact_opener_indices:
        add_issue(
            issues,
            "Body structure",
            "OBJECTIVE",
            "Comment opener is present but does not match the exact standard.",
        )

    notes_indices = [
        index for index, line in enumerate(body)
        if line.strip() == "Notes:"
    ]

    if len(notes_indices) == 0:
        add_issue(
            issues,
            "Body structure",
            "OBJECTIVE",
            "Missing exact Notes: label.",
        )
    elif len(notes_indices) > 1:
        add_issue(
            issues,
            "Body structure",
            "OBJECTIVE",
            "Multiple exact Notes: labels found.",
        )

    closing_indices = [
        index for index, line in enumerate(body)
        if line.strip() == "-->"
    ]

    if len(closing_indices) == 0:
        add_issue(
            issues,
            "Body structure",
            "OBJECTIVE",
            "Missing closing HTML comment marker '-->'.",
        )
    elif len(closing_indices) > 1:
        add_issue(
            issues,
            "Body structure",
            "OBJECTIVE",
            "Multiple closing HTML comment markers found.",
        )

    if exact_opener_indices and notes_indices and closing_indices:
        opener = exact_opener_indices[0]
        notes = notes_indices[0]
        closing = closing_indices[0]

        if not opener < notes < closing:
            add_issue(
                issues,
                "Body structure",
                "OBJECTIVE",
                "Comment opener, Notes label, and closing marker are not in the required order.",
            )
        else:
            if opener + 1 >= len(body) or body[opener + 1] != "":
                add_issue(
                    issues,
                    "Body structure",
                    "OBJECTIVE",
                    "Comment opener is not followed by a blank line.",
                )

            notes_content = body[notes + 1:closing]
            has_notes_content = any(line.strip() for line in notes_content)

            # The empty Notes scaffold has exactly three blank lines
            # between the Notes: label and the closing comment marker.
            # Once notes are populated, their length and internal spacing
            # are unrestricted by this scaffold check.
            if not has_notes_content:
                blank_lines_before_close = len(notes_content)

                if blank_lines_before_close != 3:
                    add_issue(
                        issues,
                        "Body structure",
                        "OBJECTIVE",
                        (
                            "An empty Notes section must contain exactly "
                            "three blank lines between Notes: and -->; "
                            f"found {blank_lines_before_close}."
                        ),
                    )

def inspect_filename(path, issues):
    name = path.name
    stem = path.stem
    lower_name = name.lower()

    if lower_name.endswith(".md.md"):
        add_issue(
            issues,
            "Filename",
            "OBJECTIVE",
            "Duplicated Markdown extension (.md.md).",
        )

    if path.suffix != ".md":
        add_issue(
            issues,
            "Filename",
            "OBJECTIVE",
            "Markdown extension is not lowercase .md.",
        )

    if not stem:
        add_issue(
            issues,
            "Filename",
            "OBJECTIVE",
            "Filename has an empty stem.",
        )

    if name != name.lower():
        add_issue(
            issues,
            "Filename",
            "OBJECTIVE",
            "Filename contains uppercase letters.",
        )

    if "'" in name or "’" in name:
        add_issue(
            issues,
            "Filename",
            "OBJECTIVE",
            "Filename contains an apostrophe.",
        )

    if "--" in stem:
        add_issue(
            issues,
            "Filename",
            "OBJECTIVE",
            "Filename contains consecutive hyphens.",
        )

    if stem.startswith("-"):
        add_issue(
            issues,
            "Filename",
            "OBJECTIVE",
            "Filename begins with a hyphen.",
        )

    if stem.endswith("-"):
        add_issue(
            issues,
            "Filename",
            "OBJECTIVE",
            "Filename ends with a hyphen.",
        )

    if ".." in stem:
        add_issue(
            issues,
            "Filename",
            "OBJECTIVE",
            "Filename contains consecutive periods.",
        )

    if "." in stem:
        add_issue(
            issues,
            "Filename",
            "OBJECTIVE",
            "Filename contains a period within its stem.",
        )

    if "_" in stem:
        add_issue(
            issues,
            "Filename",
            "OBJECTIVE",
            "Filename contains an underscore.",
        )

    if any(char.isspace() for char in name):
        add_issue(
            issues,
            "Filename",
            "OBJECTIVE",
            "Filename contains whitespace.",
        )

    if any(ord(char) > 127 for char in name):
        add_issue(
            issues,
            "Filename",
            "OBJECTIVE",
            "Filename contains non-ASCII characters.",
        )

    if not re.fullmatch(r"[a-z0-9-]+\.md", name):
        add_issue(
            issues,
            "Filename",
            "OBJECTIVE",
            "Filename contains unsupported punctuation or characters.",
        )

    if not stem.startswith("whether-"):
        add_issue(
            issues,
            "Naming convention",
            "REVIEW",
            "Filename does not begin with the standard whether- prefix.",
        )


def inspect_question_file(path):
    issues = []

    try:
        content = path.read_text(encoding="utf-8-sig")
    except Exception as error:
        add_issue(
            issues,
            "File access",
            "OBJECTIVE",
            f"Could not read file: {error}",
        )
        return issues

    lines = content.splitlines()

    values, closing_index = inspect_front_matter(lines, issues)
    inspect_trailing_whitespace(lines, issues)

    body_start = closing_index + 1 if closing_index is not None else None

    inspect_body(lines, body_start, values, issues)
    inspect_filename(path, issues)

    question = values.get("Question")

    if question:
        expected_name = normalize_filename_from_question(question)

        if expected_name and path.name != expected_name:
            add_issue(
                issues,
                "Filename and title",
                "REVIEW",
                (
                    "Filename differs from the mechanically normalized "
                    f"YAML Question value (comparison only): {expected_name!r}."
                ),
            )

    return issues


def inspect_duplicate_filenames(files):
    """Find case-insensitive duplicate filenames within the same folder."""
    groups = {}

    for path in files:
        key = (
            str(path.parent.relative_to(QUESTIONS_DIR)).casefold(),
            path.name.casefold(),
        )
        groups.setdefault(key, []).append(path)

    duplicates = []

    for paths in groups.values():
        if len(paths) > 1:
            duplicates.append(paths)

    return duplicates


def inspect_folder_structure():
    findings = []

    directories = [QUESTIONS_DIR]
    directories.extend(
        path for path in QUESTIONS_DIR.rglob("*")
        if path.is_dir()
    )

    for directory in directories:
        direct_markdown = [
            path for path in directory.iterdir()
            if path.is_file() and path.suffix.lower() == ".md"
        ]

        direct_subfolders = [
            path for path in directory.iterdir()
            if path.is_dir()
        ]

        if direct_markdown and direct_subfolders:
            findings.append((
                directory,
                "Folder contains both direct Markdown files and subfolders.",
            ))

    return findings


def write_report(file_results, duplicate_groups, folder_findings):
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)

    objective_count = 0
    review_count = 0
    objective_files = 0
    review_files = 0

    for issues in file_results.values():
        has_objective = any(
            issue["severity"] == "OBJECTIVE"
            for issue in issues
        )
        has_review = any(
            issue["severity"] == "REVIEW"
            for issue in issues
        )

        objective_count += sum(
            issue["severity"] == "OBJECTIVE"
            for issue in issues
        )
        review_count += sum(
            issue["severity"] == "REVIEW"
            for issue in issues
        )

        objective_files += bool(has_objective)
        review_files += bool(has_review)

    # Duplicate filename groups and mixed folders are objective findings.
    objective_count += len(duplicate_groups) + len(folder_findings)

    lines = [
        "# Repository Formatting Audit",
        "",
        "Read-only audit of question files under `questions/`.",
        "No files were modified.",
        "",
        "Objective violations are established departures from the current standards.",
        "Manual review items may be intentional and require human judgment.",
        "",
        "## Summary",
        "",
        f"- Markdown files inspected: {len(file_results)}",
        f"- Files with objective violations: {objective_files}",
        f"- Files with manual review items: {review_files}",
        f"- Objective file-level findings: {objective_count}",
        f"- Manual review findings: {review_count}",
        f"- Duplicate filename groups: {len(duplicate_groups)}",
        f"- Mixed-content folders: {len(folder_findings)}",
        "",
        "## Files with Objective Violations or Review Items",
        "",
    ]

    files_with_issues = [
        (path, issues)
        for path, issues in file_results.items()
        if issues
    ]

    if not files_with_issues:
        lines.extend([
            "No file-level findings.",
            "",
        ])

    for path, issues in files_with_issues:
        relative = path.relative_to(ROOT)

        lines.extend([
            f"### `{relative}`",
            "",
        ])

        for issue in issues:
            lines.append(
                f"- **{issue['severity']} — {issue['category']}:** "
                f"{issue['message']}"
            )

        lines.append("")

    lines.extend([
        "## Duplicate Filename Groups",
        "",
    ])

    if not duplicate_groups:
        lines.extend(["No duplicate filename groups found.", ""])
    else:
        for group in duplicate_groups:
            lines.append(
                f"### `{group[0].name}`"
            )

            for path in group:
                lines.append(
                    f"- `{path.relative_to(ROOT)}`"
                )

            lines.append("")

    lines.extend([
        "## Mixed-Content Folders",
        "",
    ])

    if not folder_findings:
        lines.extend(["No mixed-content folders found.", ""])
    else:
        for directory, message in folder_findings:
            lines.append(
                f"- **`{directory.relative_to(ROOT)}`:** {message}"
            )

        lines.append("")

    lines.extend([
        "## Interpretation",
        "",
        "- **OBJECTIVE:** A demonstrable departure from the established standard.",
        "- **REVIEW:** A possible discrepancy that requires human judgment.",
        "- A filename differing from the YAML Question is not automatically an error.",
        "- The audit does not infer whether a question's wording should be changed.",
        "- Bibliography and Notes contents are not evaluated.",
        "",
    ])

    REPORT_PATH.write_text(
        "\n".join(lines),
        encoding="utf-8",
    )


def main():
    if not QUESTIONS_DIR.is_dir():
        raise SystemExit(
            f"Questions directory not found: {QUESTIONS_DIR}"
        )

    files = sorted(
        path for path in QUESTIONS_DIR.rglob("*")
        if path.is_file() and path.suffix.lower() == ".md"
    )

    file_results = {}

    for path in files:
        file_results[path] = inspect_question_file(path)

    duplicate_groups = inspect_duplicate_filenames(files)
    folder_findings = inspect_folder_structure()

    write_report(
        file_results,
        duplicate_groups,
        folder_findings,
    )

    objective_files = sum(
        any(issue["severity"] == "OBJECTIVE" for issue in issues)
        for issues in file_results.values()
    )

    review_files = sum(
        any(issue["severity"] == "REVIEW" for issue in issues)
        for issues in file_results.values()
    )

    print("Repository formatting audit complete.")
    print(f"Markdown files inspected: {len(files)}")
    print(f"Files with objective violations: {objective_files}")
    print(f"Files with manual review items: {review_files}")
    print(f"Duplicate filename groups: {len(duplicate_groups)}")
    print(f"Mixed-content folders: {len(folder_findings)}")
    print(f"Report: {REPORT_PATH.relative_to(ROOT)}")
    print("No question files were modified.")


if __name__ == "__main__":
    main()
