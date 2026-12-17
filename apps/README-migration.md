# StudyPlanner React/TypeScript migration

This is a parallel build of the StudyPlanner site. The existing `index.html`
remains the live application; nothing in it is changed by this migration.

## Stack

- Frontend: Vite + React + TypeScript (`apps/web`)
- Backend: Express + TypeScript (`apps/api`)
- Package manager: pnpm workspace

## What is ported so far

- Application shell with professional UI copy
- GK practice: Railway, SSC and Combined chapter banks, grouped by chapter,
  with All / Unique / Repeated variants and a question runner

Everything else shows a "being migrated" notice and remains available on the
current site.

## Running locally

Install dependencies from a filesystem that supports symlinks and executable
files (Android `/sdcard` does not):

```bash
pnpm install
pnpm dev
```

- React app: http://127.0.0.1:5173
- API: http://127.0.0.1:8787

Build and test:

```bash
pnpm build
pnpm test
```

The API reads the question banks from the repository root. Override with
`DATA_DIR` if needed. The Vite dev server proxies `/api` to the Express server.

## Deployment

GitHub Pages can only host static files. The intended deployment is the built
`apps/web/dist` on Pages, with the Express API on a Node host (Render, Railway
or a VPS). Until an API host is chosen, the React preview is local-only.
