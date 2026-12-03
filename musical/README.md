# Musical

Musical is Conductor's React and TypeScript web interface. Podium serves the
generated assets and exposes the HTTP and WebSocket APIs used by the client.

## Source layout

- `frontend/src/` contains the application code.
- `frontend/public/` contains static assets and the two agent usage guides.
- `frontend/visual/` contains visual checks, current targets, and calibration
  rules.
- `src/conductor/musical/` receives generated web assets during a build. Only
  `__init__.py` is tracked.
- `tests/` contains package-level Python checks.

The desktop and mobile interfaces share stores, data access, and most feature
components. Mobile routes use `#/m/*`; mobile page shells live in
`frontend/src/mobile/`. The application stores an explicit platform choice in
`conductor.platformPref`.

## Local development

Musical requires Node.js 20.19 or later. From `musical/frontend`, install the
locked dependencies and start Vite:

```bash
npm ci
npm run dev
```

The development server prints its local URL. The Vite configuration sends
`/api` and `/ws` requests to Podium on `127.0.0.1:4099`, so run the local Podium
there before testing behavior that uses its APIs.

## Podium target

Musical always uses the Podium that serves the current page. It does not list,
add, edit, or switch between Podium servers.

- A direct `/web/` URL sends API and WebSocket requests to the same origin.
- A Site URL under `/p/<service_id>/web/` retains the `/p/<service_id>` prefix,
  so its requests continue to reach the Podium selected in Site.
- To use another Podium, return to Site and select that service. A `server`
  query parameter does not select a different Podium.

Direct entry continues to read the local credential saved for the current
origin. Site entry uses the Site session and redirects to Site login only after
the Site identity endpoint confirms that the session has expired.

## Checks

Run the frontend checks from `musical/frontend`:

```bash
npm run lint
npm run test
npm run check
npm run build
```

`npm run build` writes the production assets to
`musical/src/conductor/musical/`. The generated files are build output and are
not committed.

For a page or component layout change, update the approved design reference
first and then run:

```bash
npm run visual
```

The target list, budgets, and permitted geometry differences are defined in
`frontend/visual/manifest.mjs`. Reproduction and archival commands are in
[frontend/visual/calibration/README.md](frontend/visual/calibration/README.md).
Do not raise a threshold to replace a missing or obsolete design reference.

## Served agent guides

The build includes two static guides:

- `/web/conductor-api/SKILL.md` explains session and task operations.
- `/web/conductor-template/SKILL.md` explains template lookup, validation, and
  saving.

Their source files are under `frontend/public/`. The authoritative contracts
remain [Podium's API manual](../podium/docs/api.md) and
[template specification](../podium/docs/templates.md). When either contract
changes, update the manual first and synchronize the guides and
`podium/tests/test_documented_api_skill.py` in the same change.

## Design references

Web design rules are maintained under [designs/web](../designs/web/README.md).
Use the documented CSS variables for colors, typography, radii, and recurring
spacing. Use the shared scrolling component for every scrollable region.

## Packaging

Build Musical before creating a wheel or assembling an installer:

```bash
cd musical/frontend
npm ci
npm run build
```

Podium then serves the generated package resources under `/web/`.
