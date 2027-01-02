"""Table conversion: merged cells, nested tables and layout tables (issue #9).

Fixtures are trimmed from real bclaws.gov.bc.ca markup.
Run: uv run --with-requirements requirements.txt python -m unittest discover tests
"""

import sys
import unittest
from pathlib import Path

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bc_laws_scraper import BCLawsScraper  # noqa: E402


def convert(html: str) -> str:
    table = BeautifulSoup(html, features="xml").find("table")
    return BCLawsScraper(output_dir="unused")._table_to_markdown(table)


# Workers Compensation Act, Schedule 1: item number spans 14 rows, and one cell
# holds a nested table with an (a)/(b) list.
WCA_DISEASES = """
<table border="1" class="tablestyle2">
  <tr><td>Item</td><td>Column 1 Description of Disease</td><td>Column 2 Description of Process or Industry</td></tr>
  <tr><td rowspan="3">1</td><td>Poisoning by:</td><td></td></tr>
  <tr><td>(1) Lead</td><td>Where there is exposure to lead or lead compounds.</td></tr>
  <tr><td>(2) Mercury</td><td>Where there is exposure to mercury or mercury compounds.</td></tr>
  <tr><td>2</td><td>Infection caused by:</td><td>
    Where close and frequent contact with a source of the infection has been established and the employment necessarily involves
    <table><tr><td>(a)</td><td>the treatment, nursing or examination of</td></tr>
           <tr><td>(b)</td><td>the analysis or testing of body tissues</td></tr></table>
  </td></tr>
</table>
"""

# Nisga'a Final Agreement Act schedule: a table used only to lay out a contents list.
NISGAA_CONTENTS = """
<table border="0" class="tablestyle1">
  <tr><td colspan="2">PREAMBLE</td></tr>
  <tr><td colspan="2">CHAPTER 1 — DEFINITIONS</td></tr>
  <tr><td colspan="2">CHAPTER 2 — GENERAL PROVISIONS</td></tr>
  <tr><td></td><td>Nature of Agreement</td></tr>
  <tr><td></td><td>Agreement Is Binding</td></tr>
</table>
"""

# Clean Energy Act consequential amendments: an ordinary data table with a spacer column.
CLEAN_ENERGY_AMENDMENTS = """
<table border="0" class="tablestyle1">
  <tr><td><strong>Section(s)</strong></td><td width="35"></td><td><strong>Affected Act</strong></td></tr>
  <tbody>
    <tr><td><em>40-43</em></td><td> </td><td>BC Hydro Public Power Legacy and Heritage Contract Act</td></tr>
    <tr><td><em>44</em></td><td> </td><td>Environmental Assessment Act</td></tr>
  </tbody>
</table>
"""


class MergedCells(unittest.TestCase):
    def setUp(self):
        self.lines = convert(WCA_DISEASES).split("\n")

    def test_rowspan_keeps_values_in_their_columns(self):
        self.assertIn("|  | (1) Lead | Where there is exposure to lead or lead compounds. |", self.lines)
        self.assertIn("|  | (2) Mercury | Where there is exposure to mercury or mercury compounds. |", self.lines)

    def test_no_phantom_columns(self):
        self.assertEqual(self.lines[1], "| --- | --- | --- |")
        self.assertTrue(all(line.count("|") == 4 for line in self.lines), self.lines)

    def test_nested_table_stays_in_its_cell(self):
        row = next(line for line in self.lines if line.startswith("| 2 |"))
        self.assertIn(
            "employment necessarily involves<br>(a) the treatment, nursing or examination of"
            "<br>(b) the analysis or testing of body tissues |",
            row,
        )


class WholeDocument(unittest.TestCase):
    def test_nested_table_is_not_also_written_as_its_own_table(self):
        doc = f"<html><body><div id='title'><h3>[RSBC 2019] CHAPTER 1</h3></div>{WCA_DISEASES}</body></html>"
        md = BCLawsScraper(output_dir="unused").xhtml_to_markdown(doc, "Workers Compensation Act")
        self.assertEqual(md.count("the analysis or testing of body tissues"), 1, md)
        self.assertNotIn("| (a) |", md)


class LayoutTables(unittest.TestCase):
    def test_contents_layout_becomes_indented_list(self):
        self.assertEqual(
            convert(NISGAA_CONTENTS),
            "- PREAMBLE\n"
            "- CHAPTER 1 — DEFINITIONS\n"
            "- CHAPTER 2 — GENERAL PROVISIONS\n"
            "  - Nature of Agreement\n"
            "  - Agreement Is Binding",
        )


class DataTablesUnchanged(unittest.TestCase):
    def test_plain_table_output_is_as_before(self):
        self.assertEqual(
            convert(CLEAN_ENERGY_AMENDMENTS),
            "| Section(s) | Affected Act |\n"
            "| --- | --- |\n"
            "| 40-43 | BC Hydro Public Power Legacy and Heritage Contract Act |\n"
            "| 44 | Environmental Assessment Act |",
        )


if __name__ == "__main__":
    unittest.main()
