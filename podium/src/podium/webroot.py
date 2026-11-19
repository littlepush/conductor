"""In-process state of the Web UI static directory (work item #271).

The desktop Debug page may point the Web UI at another build directory while
the process is running; a restart serves the startup directory again. This
module holds the two values: the directory currently used (`path`,
replaceable at runtime) and the directory derived from the startup
configuration (`startup_path`, never changes in this process). Both live
only in memory — no database row, no config file write.
"""

from __future__ import annotations

from pathlib import Path


class WebrootState:
    """The Web UI static directory of this process.

    `path` is the directory static requests read at request start. The
    settings API replaces it after validating the new directory; plain
    assignment keeps the last-write-wins order of concurrent updates.
    `startup_path` never changes after startup: the Debug page shows it and
    the reset operation writes it back into `path`, which is how switching
    back to the startup directory works without a dedicated endpoint.
    """

    def __init__(self, startup_path: Path) -> None:
        resolved = startup_path.resolve()
        self.startup_path: Path = resolved
        self.path: Path = resolved
