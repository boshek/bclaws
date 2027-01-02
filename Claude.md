# BC Laws Scraper - Development Notes

## Project Goal
Scrape all BC legislation from bclaws.gov.bc.ca, convert to markdown, store in GitHub repo, and automate updates on a schedule.

## Important Context
- This does NOT need to be a CLI tool - just a simple Python script that can be run
- Target: All BC statutes and regulations
- Output format: Markdown
- Automation: GitHub Actions running weekly
- **Always use `uv` for package management** (not pip)
- **Use local .venv**: `uv pip install -r requirements.txt --python .venv/bin/python`

## Current Status

### What We've Built
1. `bc_laws_scraper.py` - Main scraper class
2. `test_single.py` - Single law test script
3. GitHub Actions workflow for automation
4. Requirements.txt, README, .gitignore

### API Discovery - SOLVED ✓

**Test case**: Age of Majority Act (ID: 96007)

**API Structure Found**:
1. **Metadata endpoint**: `https://www.bclaws.gov.bc.ca/civix/content/complete/statreg/96007`
   - Returns document info, ID (96007_01), title
   - ~2.6 KB XML

2. **Content endpoint**: `https://www.bclaws.gov.bc.ca/civix/document/id/complete/statreg/96007_01`
   - Returns full law as XHTML
   - ~11.8 KB
   - Has proper sections, subsections, paragraphs
   - Content-Type: text/html;charset=utf-8

**Key Findings**:
- Two-step process: Get metadata first, then fetch content with full ID
- Content is XHTML, not plain XML
- Structure uses div.section, proper heading tags
- Includes table of contents, section numbers, text
- Larger acts (Motor Vehicle Act, Strata Property Act, Local Government Act, ~26 in all) have no
  document in their act folder, only an "Act" subfolder. It holds one document, or one per Part
  plus a combined `<id>_multi` document; the scraper uses the combined one. Their titles can carry
  the citation ("Local Government Act [RSBC 2015] c. 1"), which is stripped for the filename.

## Converter Notes
- The body is walked in document order. Besides `div.section`, it keeps what sits between sections:
  Part / Division / Schedule headings (`p.part`, `p.division`, `p.bold`, or a fully bold line),
  schedule text, editorial notes and tables. Headings are written as `## `, like sections.
- `div#act:currency` ("This Act is current to …") is skipped: it changes weekly on every act.
- Archive fixes that change law files without a legal amendment go in `laws/corrections.json`.
- Tables: rowspan/colspan are laid out as a grid so values stay in their columns; a nested table
  (usually an (a)/(b) list) stays inside its cell, joined with `<br>`; a table with one filled cell
  per row is layout (e.g. a contents list) and is written as an indented list.
- Tests: `uv run --with-requirements requirements.txt python -m unittest discover tests`

## Known Good
- Table of contents formatting
- Quote handling (no spaces inside quotes)
- Proper spacing and punctuation
- Section numbering and formatting

## Legal Compliance

**King's Printer License Requirements:**
- ✓ Attribution to Province of BC in README
- ✓ "NOT AN OFFICIAL VERSION" disclaimer in README and each law file
- ✓ Links to official source (bclaws.gov.bc.ca)
- ✓ Reference to King's Printer License
- ✓ License URL: https://www.bclaws.ca/standards/Licence.html

**What we can do:**
- Use, copy, publish, distribute (royalty-free, perpetual)
- Convert format (XML to Markdown)
- Educational/research purposes

**What we cannot do:**
- Claim official status
- Remove disclaimers
- Imply government endorsement

## Current Configuration

**Scraper mode:** Full scrape (96XXX series, up to 600 documents)
**Rate limiting:** 0.5s between requests
**Output:** laws/statute/ and laws/regulation/ directories
**GitHub Actions:** Runs weekly (Sundays 2 AM UTC) with write permissions
