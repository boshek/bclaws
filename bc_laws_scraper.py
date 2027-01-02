#!/usr/bin/env python3
"""
BC Laws Scraper
Fetches all BC legislation from bclaws.gov.bc.ca and converts to markdown
"""

import copy
import json
import logging
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import requests
from bs4 import BeautifulSoup

# Set up logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


class BCLawsScraper:
    BASE_URL = "https://www.bclaws.gov.bc.ca"
    METADATA_URL = f"{BASE_URL}/civix/content/complete/statreg"
    DOCUMENT_URL = f"{BASE_URL}/civix/document/id/complete/statreg"

    def __init__(self, output_dir: str = "laws"):
        self.output_dir = Path(output_dir)
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "https://github.com/boshek/bclaws"})

    def clean_text(self, text: str) -> str:
        """Clean up text formatting and spacing"""
        # First, normalize whitespace
        text = re.sub(r"\s+", " ", text)
        # Fix spaces before punctuation (except quotes)
        text = re.sub(r"\s+([,;:.!?)])", r"\1", text)
        # Fix spaces after opening parenthesis
        text = re.sub(r"([(])\s+", r"\1", text)

        # Ensure space before opening quote if preceded by word (do this BEFORE cleaning inside)
        text = re.sub(r'(\w)"', r'\1 "', text)

        # Remove spaces inside quotes in one pass
        # Match: " (spaces) content (spaces) "
        # Replace with: "content"
        def fix_quoted_text(match):
            content = match.group(1).strip()
            return f'"{content}"'

        text = re.sub(r'"([^"]+)"', fix_quoted_text, text)

        # Ensure space after CLOSING quote if followed by word
        # Use lookahead/lookbehind to only match closing quotes (preceded by word char)
        text = re.sub(r'(\w)"(\w)', r'\1" \2', text)

        # Ensure space after comma
        text = re.sub(r",([^\s])", r", \1", text)

        return text.strip()

    def fetch_document_metadata(self, doc_id: str) -> dict[str, str] | None:
        """Fetch metadata for a document (returns title and full doc ID)"""
        url = f"{self.METADATA_URL}/{doc_id}"
        try:
            response = self.session.get(url, timeout=30)

            # Handle 404 - document doesn't exist (not an error)
            if response.status_code == 404:
                return None

            response.raise_for_status()

            # Parse XML to get document ID and title
            root = ET.fromstring(response.content)

            # Find the main document element
            for elem in root.findall(".//document"):
                full_id = elem.findtext("CIVIX_DOCUMENT_ID")
                title = elem.findtext("CIVIX_DOCUMENT_TITLE")
                if full_id and title:
                    return {"id": full_id, "title": title, "base_id": doc_id}

            # Larger acts keep the document one level down, in an "Act" folder.
            for elem in root.findall("dir"):
                if elem.findtext("CIVIX_DOCUMENT_TITLE") == "Act":
                    act_folder = elem.findtext("CIVIX_DOCUMENT_ID")
                    if act_folder:
                        return self._act_folder_document(act_folder, doc_id)

            return None
        except requests.exceptions.RequestException as e:
            logger.error(f"Error fetching metadata for {doc_id}: {e}")
            return None
        except Exception as e:
            logger.error(f"Unexpected error for {doc_id}: {e}")
            return None

    def _act_folder_document(self, folder_id: str, base_id: str) -> dict[str, str] | None:
        """Pick the whole-act document from an "Act" folder.

        The folder holds either one document, or one per Part plus a combined
        "<id>_multi" document with the full act. Prefer the combined one so each
        law stays a single file.
        """
        docs = [e for e in self._fetch_index(folder_id) if e["type"] == "document" and e["title"]]
        if not docs:
            return None
        doc = next((d for d in docs if d["id"].endswith("_multi")), docs[0])
        # Some combined titles carry the citation, e.g. "Local Government Act [RSBC 2015] c. 1".
        title = re.sub(r"\s*\[[^\]]+\]\s*c\.\s*\S+\s*$", "", doc["title"]).strip()
        return {"id": doc["id"], "title": title, "base_id": base_id}

    def fetch_document_content(
        self, doc_id: str, if_modified_since: str | None = None
    ) -> tuple[str, str | None, str | None]:
        """Fetch the actual XHTML content of a document.

        Returns (status, content, last_modified) where status is one of
        'ok', 'not_modified' (304), 'not_found' (404) or 'error'. content and
        last_modified are only set when status is 'ok'.
        """
        url = f"{self.DOCUMENT_URL}/{doc_id}"
        headers = {}
        if if_modified_since:
            headers["If-Modified-Since"] = if_modified_since
        try:
            response = self.session.get(url, timeout=30, headers=headers)

            if response.status_code == 304:
                return "not_modified", None, None

            if response.status_code == 404:
                return "not_found", None, None

            response.raise_for_status()
            last_modified = response.headers.get("Last-Modified")
            return "ok", response.text, last_modified
        except requests.exceptions.RequestException as e:
            logger.error(f"Error fetching content for {doc_id}: {e}")
            return "error", None, None
        except Exception as e:
            logger.error(f"Unexpected error fetching content for {doc_id}: {e}")
            return "error", None, None

    def xhtml_to_markdown(self, xhtml: str, title: str) -> str:
        """Convert XHTML document to clean markdown"""
        soup = BeautifulSoup(xhtml, features="xml")

        markdown = []
        markdown.append(f"# {title}\n")

        # Add required legal disclaimer
        markdown.append("---\n")
        markdown.append("**DISCLAIMER: THIS IS NOT AN OFFICIAL VERSION**\n")
        markdown.append(
            "\nInformation derived from [BC Laws](https://www.bclaws.gov.bc.ca) "
        )
        markdown.append(
            "under the [King's Printer License](https://www.bclaws.ca/standards/Licence.html). "
        )
        markdown.append(
            "For official versions, visit [bclaws.gov.bc.ca](https://www.bclaws.gov.bc.ca).\n"
        )

        # Extract act metadata (chapter info)
        act_title = soup.find("div", id="title")
        if act_title:
            h3 = act_title.find("h3")
            if h3:
                text = self.clean_text(h3.get_text(separator=" ", strip=True))
                markdown.append(f"*{text}*\n")

        markdown.append("\n---\n")

        # Extract main content sections (table of contents)
        contents_div = soup.find("div", id="contents")
        if contents_div:
            markdown.append("\n## Contents\n")
            # The contents are in a table with rows containing section number and title
            table = contents_div.find("table")
            if table:
                for row in table.find_all("tr"):
                    cells = row.find_all("td")
                    if len(cells) == 1 and self._classes(cells[0]) & {"part", "division"}:
                        # Part / Division / Schedule rows span the whole table
                        heading = self.clean_text(cells[0].get_text(separator=" ", strip=True))
                        if heading:
                            markdown.append(f"- *{heading}*")
                    elif len(cells) >= 2:
                        # Second cell has the number, third has the title
                        num = cells[1].get_text(strip=True)
                        title = cells[2].get_text(strip=True) if len(cells) > 2 else ""
                        if num and title:
                            markdown.append(f"- **{num}** {title}")
            markdown.append("\n---\n")

        # Walk the body in document order: sections, plus the Part / Division /
        # Schedule headings, schedule text, notes and tables that sit between them.
        for el in soup.find_all(["div", "p", "table"]):
            if el.find_parent("div", class_="section") or self._in_front_matter(el):
                continue
            if el.name == "div":
                if "section" in self._classes(el):
                    self._section_to_markdown(el, markdown)
            elif el.name == "table":
                if not el.find_parent(["table", "p"]):
                    table_md = self._table_to_markdown(el)
                    if table_md:
                        markdown.append(f"\n{table_md}\n")
            elif not el.find_parent(["p", "table"]):
                self._between_sections_to_markdown(el, markdown)

        return "\n".join(markdown)

    # act:currency holds "This Act is current to …", which changes weekly on every act.
    FRONT_MATTER_IDS = {"toolBar", "header", "title", "contents", "act:currency"}

    @staticmethod
    def _classes(el) -> set[str]:
        raw = el.get("class") or ""
        return set(raw.split() if isinstance(raw, str) else raw)

    def _in_front_matter(self, el) -> bool:
        """Toolbar, currency header, title block and contents are handled separately."""
        if el.get("id") in self.FRONT_MATTER_IDS:
            return True
        return any(p.get("id") in self.FRONT_MATTER_IDS for p in el.parents if p.name == "div")

    def _between_sections_to_markdown(self, para, markdown: list[str]) -> None:
        text = self.clean_text(para.get_text(separator=" ", strip=True))
        if not text or text.startswith(("Copyright", "Assented to")):
            return
        classes = self._classes(para)
        bold = para.find(["strong", "b"])
        all_bold = bool(bold) and self.clean_text(bold.get_text(separator=" ", strip=True)) == text
        if classes & {"part", "division", "bold"} or (all_bold and len(text) < 150):
            # Part 1 — …, Division 2 — …, Schedule 1 / Schedule of Standard Bylaws,
            # and unclassed bold lines used as headings inside schedules
            markdown.append(f"\n## {text}\n")
        elif "ednote" in classes:
            markdown.append(f"\n*{text}*\n")
        elif any(c.startswith("schIndent") and c[-1].isdigit() and int(c[-1]) >= 2 for c in classes):
            markdown.append(f"  - {text}\n")
        else:
            markdown.append(f"{text}\n")

    @staticmethod
    def _own_rows(table) -> list:
        """Rows of this table only, not of tables nested in its cells."""
        return [tr for tr in table.find_all("tr") if tr.find_parent("table") is table]

    def _cell_text(self, cell) -> str:
        """Cell text, with any nested table (usually an (a)/(b) list) kept inside the cell as lines."""
        # Work on a copy: the document walk has already listed every table, and editing
        # the tree here would make a nested table look top-level and be written twice.
        cell = copy.copy(cell)
        nested = [t for t in cell.find_all("table") if t.find_parent(["td", "th"]) is cell]
        for i, t in enumerate(nested):
            lines = [
                " ".join(filter(None, (self._cell_text(c) for c in tr.find_all(["td", "th"], recursive=False))))
                for tr in self._own_rows(t)
            ]
            t.replace_with(f" \x00{i}\x00 ")
            nested[i] = "<br>".join(filter(None, lines))
        text = self.clean_text(cell.get_text(separator=" ", strip=True))
        for i, lines in enumerate(nested):
            text = text.replace(f"\x00{i}\x00", f"<br>{lines}" if lines else "")
        return re.sub(r"\s*<br>\s*", "<br>", text).replace("|", "\\|").strip()

    def _table_grid(self, table) -> list[list[str]]:
        """Lay the table out as a grid, honouring rowspan and colspan.

        A merged cell's text goes in its top-left slot; the slots it covers stay empty.
        """
        grid, covered = [], {}  # covered: column -> rows still taken by a rowspan above
        for tr in self._own_rows(table):
            row, col = [], 0
            cells = iter(tr.find_all(["td", "th"], recursive=False))
            while True:
                if covered.get(col, 0) > 0:
                    covered[col] -= 1
                    row.append("")
                    col += 1
                    continue
                cell = next(cells, None)
                if cell is None:
                    break
                span_cols = max(1, int(cell.get("colspan") or 1))
                span_rows = max(1, int(cell.get("rowspan") or 1))
                row += [self._cell_text(cell)] + [""] * (span_cols - 1)
                if span_rows > 1:
                    for c in range(col, col + span_cols):
                        covered[c] = span_rows - 1
                col += span_cols
            # Columns to the right still covered by a rowspan
            for c in sorted(k for k, v in covered.items() if k >= col and v > 0):
                row += [""] * (c - len(row)) + [""]
                covered[c] -= 1
            grid.append(row)
        return grid

    def _table_to_markdown(self, table) -> str:
        rows = [r for r in self._table_grid(table) if any(r)]
        if not rows or rows[0][0].startswith("Copyright"):
            return ""
        width = max(len(r) for r in rows)
        rows = [r + [""] * (width - len(r)) for r in rows]
        keep = [i for i in range(width) if any(r[i] for r in rows)]  # drop spacer columns
        rows = [[r[i] for i in keep] for r in rows]

        # A table used only for layout (e.g. a contents list) has one filled cell per row.
        # Write it as a list, indented by the column the text sits in.
        if len(keep) > 1 and len(rows) >= 3 and sum(sum(map(bool, r)) == 1 for r in rows) >= 0.8 * len(rows):
            lines = []
            for r in rows:
                for depth, text in enumerate(r):
                    if text:
                        lines.append(f"{'  ' * depth}- {text}")
            return "\n".join(lines)

        lines = ["| " + " | ".join(rows[0]) + " |", "|" + " --- |" * len(keep)]
        lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
        return "\n".join(lines)

    def _section_to_markdown(self, section, markdown: list[str]) -> None:
        # Section heading
        heading = section.find("h4")
        if heading:
            heading_text = heading.get_text(strip=True)
            markdown.append(f"\n## {heading_text}\n")

        # Section paragraphs
        for para in section.find_all(["p"]):
            # Get section number
            secnum = para.find("span", class_="secnum")
            if secnum:
                num_text = secnum.get_text(strip=True)
                # Remove the number from the paragraph text
                for span in secnum.find_all("span"):
                    span.decompose()
                secnum.decompose()

                para_text = self.clean_text(
                    para.get_text(separator=" ", strip=True)
                )
                if para_text:
                    markdown.append(f"\n**{num_text}** {para_text}\n")
            else:
                para_text = self.clean_text(
                    para.get_text(separator=" ", strip=True)
                )

                if para_text and not para_text.startswith("Copyright"):
                    classes = self._classes(para)
                    if "sub" in classes:
                        markdown.append(f"  {para_text}\n")
                    elif "para" in classes:
                        markdown.append(f"  - {para_text}\n")
                    else:
                        markdown.append(f"{para_text}\n")


    def get_output_path(self, title: str, doc_type: str = "statute") -> Path:
        """Generate organized output path"""
        # Clean title for filename
        clean_title = re.sub(r"[^\w\s-]", "", title)
        clean_title = re.sub(r"[-\s]+", "_", clean_title)
        clean_title = clean_title[:100]  # Limit length

        # Get first letter for alphabetical organization
        first_letter = clean_title[0].upper() if clean_title else "A"
        if not first_letter.isalpha():
            first_letter = "0-9"

        # Create path: laws/statutes/A/filename.md
        folder = self.output_dir / doc_type / first_letter
        folder.mkdir(parents=True, exist_ok=True)

        return folder / f"{clean_title}.md"

    def _fetch_index(self, folder_id: str) -> list[dict]:
        """Fetch and parse the CIVIX XML index for a given folder ID."""
        url = f"{self.METADATA_URL}/{folder_id}"
        try:
            response = self.session.get(url, timeout=30)
            response.raise_for_status()
            root = ET.fromstring(response.content)
        except Exception as e:
            logger.error(f"Error fetching index for {folder_id}: {e}")
            return []

        entries = []
        for elem in root:
            entry = {
                "id": elem.findtext("CIVIX_DOCUMENT_ID", ""),
                "title": elem.findtext("CIVIX_DOCUMENT_TITLE", ""),
                "type": elem.findtext("CIVIX_DOCUMENT_TYPE", ""),
                "visible": elem.findtext("CIVIX_DOCUMENT_VISIBLE", "true") == "true",
                "status": elem.findtext("CIVIX_DOCUMENT_STATUS"),
            }
            if entry["id"]:
                entries.append(entry)
        return entries

    def discover_all_docs(self) -> list[dict]:
        """Walk the A-Z CIVIX index tree and return all statute act-directory entries.

        The tree has two levels above the actual document: alphabetical folders
        (A-Z) and per-act directories. Both statutes and their associated
        regulations live under each act directory. This method returns only the
        act-level directory entries - one per act - which is the correct input
        for scrape_document().
        """
        logger.info("Discovering all documents from the CIVIX index...")
        alpha_dirs = self._fetch_index("statreg")
        logger.info(f"Found {len(alpha_dirs)} top-level index folders")

        all_docs = []
        for alpha in alpha_dirs:
            if not alpha["visible"] or alpha["type"] != "dir":
                continue
            act_dirs = self._fetch_index(alpha["id"])
            for act in act_dirs:
                if act["type"] == "dir" and act["visible"]:
                    all_docs.append(act)

        logger.info(f"Discovered {len(all_docs)} act entries")
        return all_docs

    def scrape_document(
        self, doc_id: str, doc_type: str = "statute", manifest: dict | None = None
    ) -> tuple[bool, str]:
        """Scrape a single document by its act-directory ID.

        Returns (success, status) where status is 'success', 'unchanged', 'not_found', or 'error'.
        The manifest dict is updated in-place when a document is successfully fetched.
        """
        # Step 1: Get metadata (resolves act-dir ID to the full document ID and title)
        metadata = self.fetch_document_metadata(doc_id)
        if not metadata:
            return False, "not_found"

        logger.info(f"Processing {doc_id}: {metadata['title']}")

        # Step 2: Fetch content, using the stored Last-Modified date for conditional GET
        if_modified_since = (manifest or {}).get(doc_id)
        fetch_status, content, last_modified = self.fetch_document_content(
            metadata["id"], if_modified_since=if_modified_since
        )

        if fetch_status == "not_modified":
            logger.info(f"Unchanged (304): {metadata['title']}")
            return True, "unchanged"
        if fetch_status == "not_found":
            logger.warning(f"Content not found for {doc_id} ({metadata['id']})")
            return False, "not_found"
        if fetch_status != "ok" or content is None:
            logger.warning(f"Failed to fetch content for {doc_id}")
            return False, "error"

        # Step 3: Convert to markdown
        try:
            markdown = self.xhtml_to_markdown(content, metadata["title"])
        except Exception as e:
            logger.error(f"Error converting {doc_id} to markdown: {e}")
            return False, "error"

        # Step 4: Save and record the Last-Modified date in the manifest
        try:
            output_path = self.get_output_path(metadata["title"], doc_type)
            output_path.write_text(markdown, encoding="utf-8")
            if manifest is not None and last_modified:
                manifest[doc_id] = last_modified
            logger.info(f"Saved: {metadata['title']}")
            return True, "success"
        except Exception as e:
            logger.error(f"Error saving {doc_id}: {e}")
            return False, "error"

    def scrape_all(self):
        """Discover and scrape all BC statutes from the CIVIX index."""
        logger.info("Starting BC Laws scraper...")

        manifest_path = self.output_dir / "manifest.json"
        if manifest_path.exists():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            logger.info(f"Loaded manifest with {len(manifest)} entries")
        else:
            manifest = {}

        docs = self.discover_all_docs()

        successful = 0
        unchanged = 0
        not_found = 0
        errors = 0

        for i, doc in enumerate(docs, 1):
            success, status = self.scrape_document(
                doc["id"], doc_type="statute", manifest=manifest
            )

            if status == "success":
                successful += 1
            elif status == "unchanged":
                unchanged += 1
            elif status == "not_found":
                not_found += 1
            else:
                errors += 1

            time.sleep(0.5)

            if i % 50 == 0:
                logger.info(
                    f"Progress: {i}/{len(docs)} | "
                    f"{successful} saved | {unchanged} unchanged | "
                    f"{not_found} not found | {errors} errors"
                )

        manifest_path.write_text(
            json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8"
        )
        logger.info(f"Manifest saved to {manifest_path}")

        logger.info(f"\n{'=' * 60}")
        logger.info("Scraping complete!")
        logger.info(f"  Successfully scraped: {successful} documents")
        logger.info(f"  Unchanged (304):      {unchanged} documents")
        logger.info(f"  Not found (expected): {not_found} documents")
        logger.info(f"  Errors (investigate): {errors} documents")
        logger.info(f"{'=' * 60}")


def main():
    scraper = BCLawsScraper(output_dir="laws")
    scraper.scrape_all()


if __name__ == "__main__":
    main()
