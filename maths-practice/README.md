# Maths practice — All / Unique / Collapsed

Topic-wise maths quizzes generated from Mock Matrix Hub chapter-wise PYQs.

- `maths/railway/` — RRB / NTPC maths, 30 topics × 3 modes
- `maths/combined/` — SSC maths topics (30 × 3 modes) plus one **all maths combined** set (RRB + SSC)
- Each quiz: concept chips, priority (×N same type), palette, local progress, scoring +1 / −0.33

Open `index.html` to start. These are standalone files; no build step required.

## Engine integration
`index.html` and `quiz.html` now include three home cards: **Railway Maths**, **SSC Maths** and **Combined Maths**. Each loads `data-maths-priority.js` and launches its All / Unique / Collapsed sets through the existing EDIQUITY / TCS engines via `promptStartTest()`.

Combined Maths now lists one merged topic per name (RRB+SSC questions combined), with All / Unique / Collapsed, plus a final mega set.

### Reasoning
`data-reasoning-priority.js` powers three more home cards — **Railway Reasoning**, **SSC Reasoning**, **Combined Reasoning** — with the same All / Unique / Collapsed modes through the EDIQUITY / TCS engines.
