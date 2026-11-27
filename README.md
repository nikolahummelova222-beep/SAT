# SAT question database (built from the two uploaded PDFs)

Sources: `questionbank-export-2026-11-26.pdf` (Math) and `questionbank-export-2026-11-26_2.pdf` (Reading & Writing).

## Contents
- `manifest.json` - version, counts, notes. The app should read this first.
- `data/questions.json` - light index of all 4,125 extracted questions: id, subject, topic (official Domain), subtopic (official Skill), difficulty (official), answer, image paths + sizes, source page range, flags, `active`, `duplicate_of`.
- `data/text_math.json`, `data/text_rw.json` - text layer by question id (search only; Math symbols/graphs exist only in the images).
- `data/review_queue.json` - questions that need manual review, with the reason and PDF page.
- `data/qa_report.json` - verification results.
- `images/math|rw/<id>_q.webp` - question stem + answer choices; `<id>_r.webp` - rationale (show after answering).
- `tools/` - scripts used to build it. Re-run `build_db.py --pdf 1|2 --out DIR`, then `assemble.py DIR`, then `qa.py`, to refresh from updated PDFs (images and JSON are replaced; the app code does not change).

## Notes
- The PDFs have no numbered questions. Original location = `source.pdf_key`, `source.order_in_pdf`, `source.page_start/page_end`, plus the original question id.
- 3 Math questions are exact duplicates of earlier ones (same image, same key): `active=false`, `duplicate_of=<id>`.
- Answers: `mc` = letter A-D; `free_response` = typed value(s), `accepted` lists the alternatives given; `none` = the PDF has no key line (answer only appears inside the rationale image) - not invented.
