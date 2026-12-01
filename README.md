# RRB Mock Practice — Dual CBT Engines (`EDIQUITY` & `TCS`)

Bilingual (`EN` / `HI` / `EN+HI`) Railway GK & Science exam-wise and chapter-wise practice web app featuring both **EDIQUITY** and **TCS** CBT test interfaces, timed mock simulation, instant practice mode, and automatic save & resume progress.

## Live Demo
- GitHub Pages: `https://purendar950.github.io/rrb-mock-practice/`

## Question Bank Summary (`railway-summary.json`)
- **Exam-wise (`318` active mocks · `12,603` unique questions)**:
  - **RRB NTPC UG**: `90` mocks (`3,620` GK intact)
  - **RRB NTPC Graduate Level**: `74` mocks (`2,990` GK/GA intact)
  - **RRB Group D**: `48` mocks (`960` GK + `1,200` Science)
  - **RRB Technician Grade III**: `42` mocks (`420` GK + `1,680` Science)
  - **RRB ALP**: `34` mocks (`628` GA & Science intact)
  - **RRB JE**: `23` mocks (`344` GK + `691` Science)
  - **RRB Technician Grade I**: `7` mocks (`70` GK)
- **Chapter-wise (`2024` + `2025` · `324` sets · `9,853` unique questions)**:
  - **General Knowledge (GK)**: `226` quizzes (`6,359` unique Qs)
  - **Science**: `98` quizzes (`3,494` unique Qs)

## Features
- **Select Test Interface Picker** on test start: switch between **EDIQUITY** and **TCS** CBT layouts.
- **Two Modes**: **Timed CBT Exam** (Instructions -> Symbols -> CBT Timer -> Submit -> Result & Solutions) and **Instant Practice**.
- **Save & Resume**: In-progress attempts (`secIdx`, `qIdx`, answers, marks, per-question time, remaining timer) and completed scores persist automatically in `localStorage`.
- **Bilingual**: Instant switching between English (`EN`), Hindi (`HI`), and Both (`EN+HI`), plus Dark Mode and Zoom `-/+`.

## Run Locally
```bash
python3 -m http.server 8890
```
Then open `http://localhost:8890/` or `http://localhost:8890/quiz.html`.
