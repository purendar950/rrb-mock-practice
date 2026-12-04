# Maths practice — All / Unique / Collapsed

Topic-wise maths quizzes generated from Mock Matrix Hub chapter-wise PYQs.

- `maths/railway/` — RRB / NTPC maths, 30 topics × 3 modes
- `maths/combined/` — SSC maths topics (30 × 3 modes) plus one **all maths combined** set (RRB + SSC)
- Each quiz: concept chips, priority (×N same type), palette, local progress, scoring +1 / −0.33

Open `index.html` to start. These are standalone files; no build step required.

## Engine integration
`index.html` and `quiz.html` now include a **Maths Priority Sets** mode. It loads `data-maths-priority.js` and launches each set through the existing EDIQUITY / TCS test engines via `promptStartTest()`.
