"""Runs as a separate program and turns a PDF on standard input into JSON on standard output.
It imports nothing from this service: a hostile file can only hurt this short-lived process."""

import io
import json
import resource
import sys

from pypdf import PdfReader

MEMORY = 400 * 1024 * 1024


def read(data: bytes, max_pages: int, max_characters: int, layout: bool) -> dict[str, object]:
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted and not _unlocks(reader):
        return {"error": "The PDF is password protected. Save an unlocked copy first."}
    pages: list[str] = []
    left = max_characters
    for page in reader.pages[:max_pages]:
        text = page.extract_text(extraction_mode="layout" if layout else "plain")[:left]
        # Damaged fonts produce half characters, which no database accepts.
        pages.append(text.encode("utf-8", "replace").decode("utf-8"))
        left -= len(text)
        if left <= 0:
            break
    return {"pages": pages, "page_count": len(reader.pages), "cut": left <= 0}


def _unlocks(reader: PdfReader) -> bool:
    try:
        return bool(reader.decrypt(""))
    except Exception:  # An unsupported kind of encryption.
        return False


def main() -> None:
    seconds, max_pages, max_characters = map(int, sys.argv[1:4])
    resource.setrlimit(resource.RLIMIT_CPU, (seconds, seconds))
    if sys.platform == "linux":  # macOS does not support this limit.
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    try:
        result = read(sys.stdin.buffer.read(), max_pages, max_characters, sys.argv[4] == "layout")
    except Exception as e:  # pypdf raises many error types on damaged files.
        result = {"error": f"The PDF could not be read ({type(e).__name__})."}
    json.dump(result, sys.stdout)


if __name__ == "__main__":
    main()
