# GAIA project report (LaTeX, Overleaf-ready)

Report for the PCCOE B.Tech MDM Capstone Project (Generative AI), written to the department's format: A4 with the required margins, Times 12 pt,
1.5 spacing, bold centred 14 pt capital chapter titles, 12 pt section headings, the centred 10 pt footer with the page number, Roman page numbers up
to the lists and Arabic from Chapter 1, figure captions below and table captions above, IEEE references in order of first citation. The cover page and
the certificate follow your `Title page & Certificate page.docx` (names, PRNs, guide, HoD, director and group ID are filled in from the synopsis).

## Open it in Overleaf
1. Overleaf: **New Project -> Upload Project** and choose `GAIA_report_overleaf.zip`.
2. Compiler **pdfLaTeX**, main document `main.tex`. Recompile twice after edits (table of contents, lists, references).
3. If something fails to compile, copy the first error message and send it to me; **this report could not be compiled on the development machine** (no TeX engine was
   available), so it was checked with `deliverables/tools/latex_lint.py` (balanced braces and environments, every `\ref`, `\cite`, `\input` and image resolves, no
   unescaped special characters) which reports 0 errors. A first real compile may still show small layout warnings (overfull boxes, figure placement).

## What you must fill in (highlighted yellow while `\drafttrue` is set in `main.tex`)
| Where | What |
|---|---|
| `main.tex` macros | `\CertDate` (certificate date). `\ProjectTitle` is a polished version of the synopsis title; change it if your guide wants the exact synopsis wording |
| Acknowledgement | read it once; it names the guide, HoD and director |
| Chapter 1 | timeline weeks (Table 1.2); the FAO reference for the 20--40 % loss figure |
| Chapter 3, Appendix D | battery types and capacities, chassis, probe model, costs |
| Section 4.2 | the pin map marks the motor pins to confirm against your wiring |
| Chapter 5 and 6 | hardware bring-up results (Table 5.x, "pending") |
| Appendix A | paper publication details; Appendix B: plagiarism report (below 15 %) |
| Images | see `IMAGES_TO_ADD.md` (30 images; empty framed slots are shown until the files exist) |
Before printing set `\draftfalse` in `main.tex` (removes the yellow highlighting).

## Images
`IMAGES_TO_ADD.md` is generated from every image slot and lists the exact file names. Drop the files into `figures/`. Black-and-white sharp images, at most two or three per page, fit the format.

## Structure
```
main.tex                 preamble, department format rules, identity macros, document order
frontmatter/             cover, certificate, acknowledgement, abstract, abbreviations, nomenclature
chapters/ch01..ch08      Introduction, Literature, Requirements, Design, Implementation, Testing, Results, Conclusion
chapters/ch04_s*, ch05_s*  sections of the design and implementation chapters
chapters/appendix_*      A paper, B plagiarism report, C API, D hardware BOM + wiring + troubleshooting, E config + run guide, F samples
figures/diagrams/*.tex   all diagrams as TikZ (black and white, editable text)
references.bib           36 verified references from the first-half prototype; references_extra.bib: documentation and standards added now
```

## Honesty notes
* Every number in the report comes from code, from the tests that were run, or from the clearly marked worked example. The worked example (Section 4.3) is an illustration, not field data.
* Chapter 6 lists exactly what was **not** verified: live Qwen/Gemini behaviour, translation providers and web services, the real SMS launch, the APK build and on-device behaviour,
  compiling and running the extended firmware (the drive code has never run on the rover), and native-speaker review of the Hindi, Marathi, Tamil and Kannada text.
* Do not replace the placeholders with numbers you have not measured.