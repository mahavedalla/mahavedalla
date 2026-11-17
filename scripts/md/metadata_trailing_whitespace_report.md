# Metadata Trailing Whitespace Audit

Read-only unless an apply option was used.

- Mode: APPLY SAMPLE (3 files)
- Markdown files inspected: 3
- Metadata findings: 3
- Comment opener occurrences found: 1
- Files updated: 1
- Files that would be updated: 0
- Files unchanged: 2
- Files without front matter: 0

## File statuses

| Status | File |
|---|---|
| **UNCHANGED** | `questions/dhamma/discussion-of-action/discussion-of-action-in-relation-to-virtue/whether-an-act-performed-under-the-influence-of-the-defilements-is-free.md` |
| **UNCHANGED** | `questions/dhamma/discussion-of-action/discussion-of-action-in-relation-to-virtue/whether-kammic-retribution-is-just.md` |
| **UPDATED** | `questions/dhamma/discussion-of-action/discussion-of-action-in-relation-to-virtue/whether-the-consequences-of-action-is-deserved.md` |

## Excluded metadata fields

- `Date Entered`
- `Draft`
- `Last Revised`
- `Question`
- `Review Status`

## Metadata findings by field

| Field | Findings |
|---|---:|
| `Level` | 1 |
| `Number` | 1 |
| `Priority` | 1 |

## Detailed metadata findings

| File | Line | Field | Spaces | Tabs |
|---|---:|---|---:|---:|
| `questions/dhamma/discussion-of-action/discussion-of-action-in-relation-to-virtue/whether-the-consequences-of-action-is-deserved.md` | 9 | `Level` | 1 | 0 |
| `questions/dhamma/discussion-of-action/discussion-of-action-in-relation-to-virtue/whether-the-consequences-of-action-is-deserved.md` | 10 | `Priority` | 1 | 0 |
| `questions/dhamma/discussion-of-action/discussion-of-action-in-relation-to-virtue/whether-the-consequences-of-action-is-deserved.md` | 11 | `Number` | 1 | 0 |

## HTML comment opener findings

The exact sequence `<!-- ` is reported below. In apply mode, its space is removed.

| File | Line | Matching text |
|---|---:|---|
| `questions/dhamma/discussion-of-action/discussion-of-action-in-relation-to-virtue/whether-the-consequences-of-action-is-deserved.md` | 21 | `<!-- ` |

## Cleanup scope

- Eligible front-matter fields have trailing spaces and tabs removed.
- Excluded fields are not modified by the metadata cleanup.
- Markdown body content is otherwise untouched.
- In apply mode, every exact `<!-- ` occurrence in selected files is changed to `<!--`.
- Original line endings are preserved.
