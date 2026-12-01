# Little Learning 2.0 — dashboard

Next.js 16 (App Router) + Tailwind 4 + Lightweight Charts. All `/api/*` calls are proxied to the
FastAPI backend (`BACKEND_URL`, default `http://127.0.0.1:8000`), so the session cookie stays
same-origin and no secrets ever reach the browser.

```bash
npm ci
npm run dev     # http://localhost:3000
npm run build && npm start
```
