# GAIA poster (LaTeX)

**Size:** ARCH E2 landscape, 38 x 26 in (965.2 x 660.4 mm). I took "E2" to mean ARCH E2 because the reference image has the same 3:2 shape; if your department
means another size, send me the dimensions, or give the PDF to the print shop and ask them to scale it to fit (the aspect ratio is 1.46:1).

**Layout:** the department's reference poster: header (logo, college, title, students, PRNs, group, guide, department and year, QR code), banner, Problem Statement,
Architecture and Methodology (block diagram, workflow, approach), Results and Discussion (outputs gallery, graph, metrics), Conclusion, Key Project Outcome / Impact, References.

## Compile
Overleaf: upload `GAIA_poster_overleaf.zip`, compiler pdfLaTeX, main document `main.tex`, **compile twice** (the drawing is positioned relative to the page).
This file could not be compiled on the development machine; it was checked with `deliverables/tools/latex_lint.py` and its coordinates were checked by hand
(every panel and slot lies inside its container). If a compile error appears, send me the first message.

## Images to add (put the files into `figures/`; dashed placeholders show until then)
| File | Slot | What |
|---|---|---|
| `qr_demo.png` | header, right | QR code to the project demo (video or page) |
| `poster_rover_1.jpg` | Results, left top | photograph of the assembled rover |
| `poster_rover_2.jpg` | Results, left bottom | rover in the field or being driven |
| `poster_app_1.png` ... `poster_app_6.png` | Results, 3 x 2 grid | app screens (portrait): Home, Ask, Diagnose, Rover, Admin, a Hindi screen |
The logo `figures/pccoe_logo.png` is already included. Portrait screenshots fit best at about 9:19.5.

## What the numbers are
Only measured values are shown: 125 backend + 255 agent + 137 application tests (517), 46 integration checks (18 + 28), 12 agent tools, 5 languages, 46 backend endpoints.
"Live-model latency" is left as "to measure" because the live model has not been run. Change a value in the "Performance Metrics" table only after measuring it.