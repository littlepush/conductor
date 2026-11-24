"""Shared pytest configuration for repository tests.

Also hosts the conductor service test fixtures: pytest registers every
package-level ``conftest.py`` under the shared module name ``conftest``
(whichever loads last wins), so a second package-level conftest would
break the other packages' explicit ``from conftest import ...`` imports.
The root file is the one safe home for cross-package fixtures; conductor's
importable test helpers live in ``conductor/tests/helpers.py`` under a
unique module name. The public-origin constant is inlined here because
importing ``conductor.tests.helpers`` would resolve ``conductor`` to the
installed root package, not this repository directory.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from aiohttp.test_utils import TestClient, TestServer

from conductor_service.config import Config
from conductor_service.server import create_app

# Same value as PUBLIC_URL in conductor/tests/helpers.py.
PUBLIC_URL = "https://conductor.example"


def pytest_configure(config: pytest.Config) -> None:
    """Place pytest temporary files under the shared agent temporary directory."""
    if config.option.basetemp is None:
        root = Path.home() / ".agents" / "tmp"
        root.mkdir(parents=True, exist_ok=True)
        run_directory = tempfile.TemporaryDirectory(
            prefix="conductor-pytest-",
            dir=root,
        )
        config.add_cleanup(run_directory.cleanup)
        run_root = Path(run_directory.name)
        config.option.basetemp = run_root / "pytest"
        baton_home = run_root / "baton-home"
    else:
        baton_home = Path(config.option.basetemp) / "baton-home"
    os.environ["BATON_HOME"] = str(baton_home)


@pytest.fixture
def service_config(tmp_path) -> Config:
    """A config with a temporary data directory and a deterministic public origin."""
    return Config(host="127.0.0.1", port=0, home=tmp_path, public_url=PUBLIC_URL)


@pytest_asyncio.fixture
async def client(service_config) -> AsyncIterator[TestClient]:
    """The real app in one process: real SQLite file, real middlewares."""
    async with TestClient(TestServer(create_app(service_config))) as test_client:
        yield test_client
