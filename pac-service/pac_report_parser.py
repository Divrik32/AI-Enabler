import re
import pymupdf
from pathlib import Path


CHECKPOINTS = {
    "Basic Requirements": [
        "PDF Syntax",
        "Fonts",
        "Content",
        "Embedded Files",
        "Natural language"
    ],
    "Logical structure": [
        "Structure elements",
        "Structure tree",
        "Role mapping",
        "Alternative Descriptions"
    ],
    "Metadata and Settings": [
        "Metadata",
        "Document settings"
    ]
}


def parse_pac_report(report_path):

    report_path = Path(report_path)

    if not report_path.is_file():
        raise FileNotFoundError(str(report_path))

    with pymupdf.open(str(report_path)) as doc:
        text = "\n".join(
            page.get_text("text", sort=True)
            for page in doc
        )

    def extract(pattern):
        match = re.search(
            pattern,
            text,
            re.IGNORECASE | re.MULTILINE
        )
        return match.group(1).strip() if match else None

    def number(value):
        return 0 if value in ("-", "–", "—") else int(
            value.replace(",", "")
        )

    # Compliance status
    if re.search(
        r"This PDF file is not PDF/UA compliant",
        text,
        re.IGNORECASE
    ):
        compliant = False

    elif re.search(
        r"This PDF file is PDF/UA compliant",
        text,
        re.IGNORECASE
    ):
        compliant = True

    else:
        raise ValueError("PAC compliance status not found")

    # Document information
    title = extract(r"^\s*Title[ \t]*\n\s*([^\n]+)")
    filename = extract(r"^\s*Filename[ \t]*\n\s*([^\n]+)")

    metadata = re.search(
        r"Language\s+Tags\s+Pages\s+Size\s*\n"
        r"\s*(\S+)\s+(\d+)\s+(\d+)\s+"
        r"([\d.,]+\s*[A-Za-z]+)",
        text,
        re.IGNORECASE
    )

    document = {
        "title": title,
        "filename": filename,
        "language": metadata.group(1) if metadata else None,
        "tags": int(metadata.group(2)) if metadata else None,
        "pages": int(metadata.group(3)) if metadata else None,
        "size": metadata.group(4) if metadata else None
    }

    standard = extract(
        r"(PDF/UA-\d+)"
    )

    checked_at = extract(
        r"(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2})"
    )

    version = extract(
        r"Version:\s*([\d.]+)"
    )

    checkpoints = []
    missing = []

    total_passed = 0
    total_warned = 0
    total_failed = 0

    for category, names in CHECKPOINTS.items():

        for name in names:

            pattern = (
                r"^[ \t]*"
                + re.escape(name)
                + r"[ \t]+([\d,]+|[-–—])"
                + r"[ \t]+([\d,]+|[-–—])"
                + r"[ \t]+([\d,]+|[-–—])[ \t]*$"
            )

            match = re.search(
                pattern,
                text,
                re.IGNORECASE | re.MULTILINE
            )

            if not match:
                missing.append(name)
                continue

            passed = number(match.group(1))
            warned = number(match.group(2))
            failed = number(match.group(3))

            total_passed += passed
            total_warned += warned
            total_failed += failed

            checkpoints.append({
                "category": category,
                "name": name,
                "passed": passed,
                "warnings": warned,
                "failed": failed
            })

    if missing:
        raise ValueError(
            "Missing PAC checkpoints: " + ", ".join(missing)
        )

    return {
        "checker": "PAC",
        "version": version,
        "standard": standard,
        "checkedAt": checked_at,
        "compliant": compliant,
        "status": "COMPLIANT" if compliant else "NOT_COMPLIANT",
        "document": document,
        "summary": {
            "passed": total_passed,
            "warnings": total_warned,
            "failed": total_failed,
            "total": total_passed + total_warned + total_failed
        },
        "checkpoints": checkpoints
    }


if __name__ == "__main__":

    import json

    reports = Path(__file__).resolve().parent / "reports"

    latest = max(
        reports.glob("*.pdf"),
        key=lambda p: p.stat().st_mtime
    )

    result = parse_pac_report(latest)

    print(json.dumps(result, indent=4, ensure_ascii=True))
