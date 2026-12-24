"""Reads PDFs in a child process with limits on time, memory, pages and characters."""

from __future__ import annotations

import json
import math
from pathlib import Path

from foundation.application.ports import PdfText
from foundation.domain.errors import InvalidInput

from .children import run_child

CHILD = Path(__file__).with_name("pdf_child.py")
MEMORY_MB = 400  # as in the program


class ChildProcessPdfReader:
    """`layout` keeps columns apart, which tables need. Without it, sentences stay in one piece."""

    def __init__(self, max_pages: int, max_characters: int, *, layout: bool = False, seconds: float = 30):
        self._limits = (str(max_pages), str(max_characters), "layout" if layout else "plain")
        self._seconds = seconds

    async def read(self, data: bytes) -> PdfText:
        arguments = (str(math.ceil(self._seconds)), *self._limits)
        ended = await run_child(CHILD, *arguments, data=data, seconds=self._seconds, memory_mb=MEMORY_MB)
        if ended.code is None:
            raise InvalidInput(f"Reading the PDF took longer than {self._seconds:g} seconds.")
        try:
            result = json.loads(ended.output)
        except ValueError as e:
            raise InvalidInput("The PDF could not be read. It may be damaged or need too much memory.") from e
        if "error" in result:
            raise InvalidInput(result["error"])
        return PdfText(**result)
