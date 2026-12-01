"""Check tagged report values against local JSON, plus local Markdown links."""
import argparse
from decimal import Decimal
import json
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

PROJECT = Path(__file__).resolve().parents[1]
ROOT = PROJECT.parent
REPORT = ROOT / "REPORT.md"
OUT = PROJECT / "_archive/verify_report.json"
TAG = re.compile(r"<!--\s*metric:\s*([^#\s]+)#([\w.-]+)\s*-->\s*([+-]?\d+(?:\.\d+)?)(%?)\s*<!--\s*/metric\s*-->")
LINK = re.compile(r"!?\[[^\]\n]*\]\(\s*(?:<([^>\n]+)>|((?:[^\s()]+|\([^()]*\))+))(?:\s+[\"'][^\"'\n]*[\"'])?\s*\)")
REFERENCE = re.compile(r"(?m)^\s{0,3}\[[^\]\n]+\]:\s*(?:<([^>\n]+)>|([^\s]+))")
NUMBER = re.compile(r"(?<![\w.-])[+-]?\d+(?:\.\d+)?", re.ASCII)
PROJECT_ID = re.compile(r"\b(?:VIS-\d+|[ESR]\d+)\b")
CODE_BLOCK = re.compile(r"(?ms)^\s{0,3}(`{3,}|~{3,})[^\n]*\n.*?^\s{0,3}\1[^\n]*$")


def text(path):
    return path.read_text(encoding="utf-8-sig")


def verify_values(report):
    errors = []
    sources = {}
    tags = list(TAG.finditer(report))
    for tag in tags:
        filename, field, shown, percent = tag.groups()
        lineno = report.count("\n", 0, tag.start()) + 1
        try:
            path = (ROOT / filename).resolve()
            if not path.is_relative_to(PROJECT / "artifacts") or path.suffix.lower() != ".json":
                raise ValueError("Metric source must be a repository JSON file")
            if path not in sources:
                sources[path] = json.loads(text(path), parse_float=Decimal)
            expected = sources[path]
            for key in field.split("."):
                expected = expected[int(key)] if isinstance(expected, list) else expected[key]
            if isinstance(expected, bool) or not isinstance(expected, (int, Decimal)):
                raise ValueError("Expected a JSON number")
            expected = Decimal(expected) * (100 if percent else 1)
            shown_value = Decimal(shown)
            tolerance = Decimal(5).scaleb(shown_value.as_tuple().exponent - 1)
            if abs(shown_value - expected) > tolerance:
                raise ValueError(f"{shown}{percent} differs from stored {expected}{percent}")
        except (KeyError, IndexError, ValueError, TypeError, OSError) as error:
            errors.append({"line": lineno, "source": filename, "field": field, "error": str(error)})

    # Keep surrounding prose and labels visible. Link destinations and project IDs
    # are identifiers, while every numerical assertion needs a metric tag.
    uncovered = TAG.sub(lambda m: "\n" * m[0].count("\n"), report)
    uncovered = LINK.sub(lambda m: m[0][:m[0].index("]") + 1], uncovered)
    uncovered = PROJECT_ID.sub("", uncovered)
    for lineno, line in enumerate(uncovered.splitlines(), 1):
        if "metric:" in line or "/metric" in line:
            errors.append({"line": lineno, "error": "Malformed metric tag"})
        for number in NUMBER.finditer(line):
            errors.append({"line": lineno, "error": f"Untagged number: {number[0]}"})
    if not tags:
        errors.append({"error": "No metric tags found"})
    return len(tags), errors


def anchors(path):
    explicit = set(re.findall(r"""(?:id|name)=["']([^"']+)["']""", text(path)))
    seen = {}
    if path.suffix.lower() == ".md":
        for heading in re.findall(r"(?m)^ {0,3}#{1,6}\s+(.+?)\s*#*\s*$", text(path)):
            heading = LINK.sub(lambda m: m[0][1:m[0].index("]")], heading)
            slug = re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")
            count = seen.get(slug, 0)
            explicit.add(f"{slug}-{count}" if count else slug)
            seen[slug] = count + 1
    return explicit


def verify_links(files):
    checked = 0
    errors = []
    for path in files:
        content = CODE_BLOCK.sub("", text(path))
        for match in sorted([*LINK.finditer(content), *REFERENCE.finditer(content)], key=lambda m: m.start()):
            destination = match[1] or match[2]
            parsed = urlsplit(destination)
            if parsed.scheme or parsed.netloc:
                continue
            checked += 1
            target = (path.parent / unquote(parsed.path)).resolve() if parsed.path else path
            missing = (not target.is_relative_to(ROOT) or target.is_relative_to(PROJECT / "_archive")
                       or not target.exists())
            if not missing and parsed.fragment and target.suffix.lower() in {".md", ".html", ".htm"}:
                missing = unquote(parsed.fragment) not in anchors(target)
            if missing:
                errors.append({"file": path.relative_to(ROOT).as_posix(), "target": destination})
    return checked, errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report-only", action="store_true", help="Limit link checks to REPORT.md")
    args = parser.parse_args()
    metrics, errors = verify_values(text(REPORT))
    files = [REPORT] if args.report_only else [REPORT, ROOT / "README.md"]
    links, bad_links = verify_links(files)
    result = {"report": REPORT.relative_to(ROOT).as_posix(), "numbers_checked": metrics,
              "number_mismatches": len(errors), "number_errors": errors,
              "markdown_files_checked": len(files), "relative_links_checked": links,
              "dead_links": len(bad_links), "link_errors": bad_links}
    output = json.dumps(result, ensure_ascii=False, indent=2)
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(output + "\n", encoding="utf-8")
    print(output)
    return int(bool(errors or bad_links))


if __name__ == "__main__":
    raise SystemExit(main())
