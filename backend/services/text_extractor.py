# import io
# import re
# from pathlib import Path

# from fastapi import HTTPException, UploadFile


# class TextExtractor:
#     async def extract(self, upload: UploadFile) -> tuple[str, list[str]]:
#         content = await upload.read()
#         suffix = Path(upload.filename or "").suffix.lower()

#         if suffix == ".pdf":
#             text, links = self._extract_pdf(content)
#         elif suffix == ".docx":
#             text, links = self._extract_docx(content)
#         elif suffix == ".txt":
#             text = content.decode("utf-8", errors="ignore")
#             links = self._extract_urls(text)
#         else:
#             raise HTTPException(
#                 status_code=400,
#                 detail="Unsupported resume type. Upload PDF, DOCX, or TXT.",
#             )

#         cleaned = self._clean_text(text)
#         return cleaned, sorted(set(links + self._extract_urls(cleaned)))

#     def _extract_pdf(self, content: bytes) -> tuple[str, list[str]]:
#         try:
#             import fitz

#             doc = fitz.open(stream=content, filetype="pdf")
#             pages = []
#             links = []
#             for page in doc:
#                 pages.append(page.get_text("text", sort=True))
#                 for link in page.get_links():
#                     uri = link.get("uri")
#                     if uri:
#                         links.append(uri)
#             return "\n\n".join(pages), links
#         except Exception:
#             pass

#         try:
#             import pdfplumber

#             pages = []
#             links = []
#             with pdfplumber.open(io.BytesIO(content)) as pdf:
#                 for page in pdf.pages:
#                     pages.append(page.extract_text(layout=True) or "")
#                     for annotation in page.annots or []:
#                         uri = (annotation.get("data") or {}).get("URI")
#                         if uri:
#                             links.append(uri)
#             return "\n\n".join(pages), links
#         except Exception as exc:
#             raise HTTPException(status_code=422, detail="Could not extract PDF text.") from exc

#     def _extract_docx(self, content: bytes) -> tuple[str, list[str]]:
#         try:
#             from docx import Document
#         except ImportError as exc:
#             raise HTTPException(status_code=500, detail="python-docx is not installed.") from exc

#         doc = Document(io.BytesIO(content))
#         blocks = [p.text for p in doc.paragraphs if p.text.strip()]
#         for table in doc.tables:
#             for row in table.rows:
#                 cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
#                 if cells:
#                     blocks.append(" | ".join(cells))

#         links = []
#         for rel in doc.part.rels.values():
#             if "hyperlink" in rel.reltype:
#                 links.append(rel.target_ref)
#         return "\n".join(blocks), links

#     def _clean_text(self, text: str) -> str:
#         text = text.replace("\x00", " ")
#         text = re.sub(r"[ \t]+", " ", text)
#         text = re.sub(r"\n{3,}", "\n\n", text)
#         return "\n".join(line.strip() for line in text.splitlines() if line.strip())

#     def _extract_urls(self, text: str) -> list[str]:
#         return re.findall(r"https?://[^\s,)>\]]+|(?:www\.)[^\s,)>\]]+", text, flags=re.I)
import io
import re
from pathlib import Path

from fastapi import HTTPException, UploadFile


class TextExtractor:
    async def extract(self, upload: UploadFile) -> tuple[str, list[str]]:
        content = await upload.read()
        suffix = Path(upload.filename or "").suffix.lower()

        if suffix == ".pdf":
            text, links = self._extract_pdf(content)
        elif suffix == ".docx":
            text, links = self._extract_docx(content)
        elif suffix == ".txt":
            text = content.decode("utf-8", errors="ignore")
            links = self._extract_urls(text)
        else:
            raise HTTPException(
                status_code=400,
                detail="Unsupported resume type. Upload PDF, DOCX, or TXT.",
            )

        cleaned = self._clean_text(text)
        return cleaned, sorted(set(links + self._extract_urls(cleaned)))

    # ------------------------------------------------------------------
    # PDF extraction  (fitz primary → pdfplumber fallback)
    # ------------------------------------------------------------------

    def _extract_pdf(self, content: bytes) -> tuple[str, list[str]]:
        try:
            import fitz

            doc = fitz.open(stream=content, filetype="pdf")
            pages, links = [], []

            for page in doc:
                for link in page.get_links():
                    uri = link.get("uri")
                    if uri:
                        links.append(uri)

                page_text = self._extract_page_multicolumn_fitz(page)
                pages.append(page_text)

            return "\n\n".join(pages), links

        except Exception:
            pass

        # pdfplumber fallback
        try:
            import pdfplumber

            pages, links = [], []
            with pdfplumber.open(io.BytesIO(content)) as pdf:
                for page in pdf.pages:
                    for annotation in page.annots or []:
                        uri = (annotation.get("data") or {}).get("URI")
                        if uri:
                            links.append(uri)

                    page_text = self._extract_page_multicolumn_plumber(page)
                    pages.append(page_text)

            return "\n\n".join(pages), links

        except Exception as exc:
            raise HTTPException(
                status_code=422, detail="Could not extract PDF text."
            ) from exc

    # ------------------------------------------------------------------
    # Multi-column logic — PyMuPDF (fitz)
    # ------------------------------------------------------------------

    def _extract_page_multicolumn_fitz(self, page) -> str:
        """
        Detect whether the page has multiple columns by analysing the
        x-positions of text blocks. If columns are found, sort blocks
        column-first (left -> right) then top-to-bottom within each
        column so reading order is preserved.
        """
        raw_blocks = [
            b for b in page.get_text("blocks", sort=False)
            if b[6] == 0 and b[4].strip()   # type 0 = text, skip empty
        ]

        if not raw_blocks:
            return page.get_text("text", sort=True)

        columns = self._detect_columns_fitz(page, raw_blocks)

        if len(columns) <= 1:
            raw_blocks.sort(key=lambda b: (b[1], b[0]))
            return "\n".join(b[4].strip() for b in raw_blocks)

        # Multi-column: sort within each column by y0, then join columns
        parts = []
        for col_blocks in columns:
            col_blocks.sort(key=lambda b: b[1])
            parts.append("\n".join(b[4].strip() for b in col_blocks))

        return "\n".join(parts)

    def _detect_columns_fitz(self, page, blocks: list) -> list[list]:
        """
        Split blocks into columns using gap-detection on x-midpoints.

        1. Compute x-midpoint of every block.
        2. Sort midpoints and look for gaps > 20% of page width.
           Each gap = a new column boundary.
        3. Assign each block to the column whose x-range it falls in.
        """
        page_width = page.rect.width
        gap_threshold = page_width * 0.20

        midpoints = sorted(set((b[0] + b[2]) / 2 for b in blocks))

        boundaries = [midpoints[0]]
        for prev, curr in zip(midpoints, midpoints[1:]):
            if curr - prev > gap_threshold:
                boundaries.append(curr)
        boundaries.append(page_width + 1)

        if len(boundaries) <= 2:
            return [blocks]   # single column

        num_cols = len(boundaries) - 1
        col_buckets: list[list] = [[] for _ in range(num_cols)]

        for block in blocks:
            bx_mid = (block[0] + block[2]) / 2
            for i in range(num_cols):
                if bx_mid < boundaries[i + 1]:
                    col_buckets[i].append(block)
                    break

        return [b for b in col_buckets if b]

    # ------------------------------------------------------------------
    # Multi-column logic — pdfplumber fallback
    # ------------------------------------------------------------------

    def _extract_page_multicolumn_plumber(self, page) -> str:
        """
        pdfplumber-based multi-column extraction.
        Uses word-level x0 positions to detect column boundaries,
        then crops and extracts each column region independently.
        """
        words = page.extract_words(x_tolerance=3, y_tolerance=3)
        if not words:
            return page.extract_text(layout=True) or ""

        col_boundaries = self._detect_columns_plumber(page, words)

        if len(col_boundaries) <= 1:
            return page.extract_text(layout=True) or ""

        parts = []
        for x_start, x_end in col_boundaries:
            col_region = page.crop((x_start, 0, x_end, page.height))
            col_text = col_region.extract_text(layout=True) or ""
            if col_text.strip():
                parts.append(col_text.strip())

        return "\n".join(parts)

    def _detect_columns_plumber(self, page, words: list[dict]) -> list[tuple[float, float]]:
        """
        Detect column x-ranges by finding gaps in word x0 positions.
        Returns list of (x_start, x_end) tuples, one per column.
        """
        page_width = page.width
        gap_threshold = page_width * 0.20

        x0_positions = sorted(set(w["x0"] for w in words))

        col_starts = [x0_positions[0]]
        for prev, curr in zip(x0_positions, x0_positions[1:]):
            if curr - prev > gap_threshold:
                col_starts.append(curr)

        if len(col_starts) <= 1:
            return [(0, page_width)]

        boundaries = []
        for i, start in enumerate(col_starts):
            end = col_starts[i + 1] - 1 if i + 1 < len(col_starts) else page_width
            boundaries.append((start, end))

        return boundaries

    # ------------------------------------------------------------------
    # DOCX extraction  (multi-column via section layout detection)
    # ------------------------------------------------------------------

    def _extract_docx(self, content: bytes) -> tuple[str, list[str]]:
        try:
            from docx import Document
        except ImportError as exc:
            raise HTTPException(
                status_code=500, detail="python-docx is not installed."
            ) from exc

        doc = Document(io.BytesIO(content))
        blocks: list[str] = []

        # Detect multi-column sections via Word's sectPr → cols element
        col_count = self._docx_section_columns(doc)
        para_texts = [p.text for p in doc.paragraphs]

        if col_count >= 2:
            # Multi-column DOCX: paragraphs already flow in correct XML
            # reading order (column by column), so just filter blanks.
            blocks = [t for t in para_texts if t.strip()]
        else:
            blocks = [t for t in para_texts if t.strip()]

        # Tables
        for table in doc.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                if cells:
                    blocks.append(" | ".join(cells))

        # Hyperlinks
        links: list[str] = []
        for rel in doc.part.rels.values():
            if "hyperlink" in rel.reltype:
                links.append(rel.target_ref)

        return "\n".join(blocks), links

    def _docx_section_columns(self, doc) -> int:
        """
        Return the maximum column count across all sections of the document.
        Falls back to 1 if the XML element is absent.
        """
        try:
            from docx.oxml.ns import qn

            max_cols = 1
            for section in doc.sections:
                cols_el = section._sectPr.find(qn("w:cols"))
                if cols_el is not None:
                    num = cols_el.get(qn("w:num"))
                    if num and int(num) > max_cols:
                        max_cols = int(num)
            return max_cols
        except Exception:
            return 1

    # ------------------------------------------------------------------
    # Shared utilities
    # ------------------------------------------------------------------

    def _clean_text(self, text: str) -> str:
        text = text.replace("\x00", " ")
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return "\n".join(line.strip() for line in text.splitlines() if line.strip())

    def _extract_urls(self, text: str) -> list[str]:
        return re.findall(
            r"https?://[^\s,)>\]]+|(?:www\.)[^\s,)>\]]+",
            text,
            flags=re.IGNORECASE,
        )