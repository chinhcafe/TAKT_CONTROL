"""One xlsx file per production line: read / check (xlsx.py), what it would change (plan.py), export.

Writing the result is done by the owner of the data: StationController.apply_line_file (station) and
hub/linefile.py (line hub). The database stays the running truth; a file acts only when it is imported.
"""

from .model import Issue, LineDoc, LineFileError
from .xlsx import read, write


def load(data: bytes) -> tuple[LineDoc, list[Issue]]:
    """Read a file for importing. Raises LineFileError when it has any error; returns the warnings."""
    doc, issues = read(data)
    if any(i.level == "error" for i in issues):
        raise LineFileError(issues)
    return doc, issues


__all__ = ["Issue", "LineDoc", "LineFileError", "load", "read", "write"]
