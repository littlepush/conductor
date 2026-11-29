# Version Management

Conductor uses one semantic version in `X.Y.Z` form for every product package.

The authoritative version sources are:

- `src/conductor/__init__.py`
- `baton/src/baton/__init__.py`
- `podium/src/podium/__init__.py`
- `musical/src/conductor/musical/__init__.py`
- `musical/frontend/package.json` and both root entries in `package-lock.json`
- `musical/frontend/src/python-template/__init__.py`
- `stand/Sources/StandKit/Version.swift`

Update every source with:

```sh
./tools/sync-versions.sh <version>
```

Preview an update without changing files:

```sh
./tools/sync-versions.sh --dry-run <version>
```

The tool accepts an optional leading `v`, validates the version, and updates the listed files together. Release tags use `vX.Y.Z`. `tests/test_version.py` verifies that the package versions remain identical.

The standalone `conductor-site` service is versioned in its own repository and is not updated by this script. The `conductor-shell` deployment version separately records the exact site and product commits used for a release.
