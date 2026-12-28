# Frontend

Next.js static site: the landing page and the forecast map. It is built from
the published forecasts (`SEASONAL_PUBLISHED_SOURCE`), reads the map tiles
straight from the published store (`NEXT_PUBLIC_PUBLISHED_URL`) and asks the
API (`NEXT_PUBLIC_API_URL`) only for point values. See `.env.example`, and the
repository README for running it locally.

All interface text is in `messages/<language>.json`; the theme tokens are in
`src/app/globals.css`.

```
npm ci
npm run lint
npm run typecheck
npm run build        # writes out/
npm run screenshots  # Playwright, with the local servers running
```
