# RRB & SSC Mock Practice — Dual CBT Engines (`EDIQUITY` & `TCS`)

Bilingual (`EN` / `HI` / `EN+HI`) **Railway (RRB)** & **SSC** GK, Science & Computer PYQ practice web app with a 1-tap **Board Switcher (`🚂 Railway` | `🏛️ SSC`)**, featuring **EDIQUITY** and **TCS** CBT test interfaces, AI Tutor popup (free Pollinations + custom providers), Revision & Insights Hub, Global Search, and Offline Android PWA support.

## Live Demo
- GitHub Pages: `https://purendar950.github.io/rrb-mock-practice/`

## Question Bank Summary

### Railway (`railway-summary.json`)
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

### SSC (`ssc-summary.json`) — `13,684` Combined Unique PYQs
- **Exam-wise (`381` active mocks across `7` SSC exams · `9,895` unique questions)**:
  - **SSC CGL**: `142` mocks (`3,550` GK + `160` Tier 2 Computer)
  - **SSC GD Constable**: `60` mocks (`1,200` GK)
  - **SSC Selection Post**: `56` mocks (`1,400` GK across Matric / HSL / Grad)
  - **SSC CHSL**: `51` mocks (`1,270` GK + `15` Tier 2 Computer)
  - **SSC MTS**: `36` mocks (`900` GK extracted cleanly from English+GK)
  - **SSC Stenographer**: `20` mocks (`1,000` General Awareness)
  - **SSC CPO**: `16` Tier 1 mocks (`400` GA; Tier 2 is English only)
- **Chapter-wise (`635` quizzes across `2025` & `2026` · `11,849` unique questions)**:
  - **General Awareness (`ssc-sub` 2025+2026 & `exam-ssc-sub` CGL/Phase/Steno 2026)**: `627` quizzes (`11,204` unique Qs)
  - **Computer Knowledge (`ssc-sub` 2025)**: `8` quizzes (`645` unique Qs)

### Computer Operator (`data-board-cop.js` + `data-board-cop-chapter.js`)
- **Board:** `💻 Computer Operator` (UP Police Computer Operator)
- **Full mocks:** `5` previous-year papers × `160` questions (`800` Qs), with English/Hindi text, options and detailed solutions
  - 01 Nov 2025 · 19 May 2016 Shift 1 · 19 May 2016 Shift 2 · Grade A 2013 · 21 Dec 2018 Shift 1
- **Sectional tests:** `84` Computer sets under Chapter-wise → organised by official syllabus section and subtopic, plus paper-wise sets:
  - `48` subtopic-wise sets (Introduction to Computers, DBMS, Boolean Algebra, Networks, MS Office, Data Structures, …)
  - `5` original PYP papers × `80` Qs (`400` Qs)
  - `10` Computer Operator Full Tests × `80` computer Qs
  - `6` ASI Previous Year Papers × `25` computer Qs
  - `15` ASI Full Tests × `25` computer Qs
- Uses the same original EDIQUITY / TCS CBT engines, attempt history, saved questions, revision and offline PWA as all other boards.

### Current Affairs 2026 (`data-current-affairs.js`)
- **13 sections · 1,240 MCQs with solutions** from *PARMAR SSC Current Affairs Shot (IInd Edition 2026)* — Science & Technology (87), Reports & Rankings (105), Government Schemes (51), Appointments (43), Sports (275), Important Days (64), Awards & Honours (145), Government Bills (66), Books & Authors (24), Union Budget 2026–27 (60), Defence (95), National & State News (135), International News (90).
- **Appointments** is split into 16 named sub-sections (Constitutional Posts, Parliamentary Posts, Central Administration, Armed Forces, PSUs, Railways, International Organisations, Ambassadors/High Commissioners, etc.) plus a full-section set.
- Added as a Home card, workspace mode card, board tab and side-nav item, styled like the existing modules and run through the same **EDIQUITY / TCS** test engine (Timed CBT / Practice / No Timer), attempt history, saved questions and global search.

## Run Locally
```bash
python3 -m http.server 8890
```
Then open `http://localhost:8890/`. (`quiz.html` is only a copy of `index.html` generated at deploy time so old links keep working; it is not stored in the repo.)
