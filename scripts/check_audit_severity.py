"""Fail on serious Python advisories and warn about the rest.

uv audit reports advisories without a severity. This reads its JSON report,
looks each advisory up in OSV (GitHub's reviewed severity), and:

- fails on high and critical advisories
- fails when a severity cannot be determined, so nothing is skipped silently
- prints a GitHub Actions warning for low and moderate advisories
- warns about archived and deprecated packages, fails on any other status
  such as quarantined

Usage: python scripts/check_audit_severity.py UV_AUDIT_REPORT.json
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

OSV_URL = "https://api.osv.dev/v1/vulns/"
LEVELS = {"LOW": 1, "MODERATE": 2, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}
BLOCKING_LEVEL = LEVELS["HIGH"]
WARNING_STATUSES = {"archived", "deprecated"}


def osv_severity(advisory_id: str) -> str | None:
    """GitHub's severity for one advisory ID, or None when OSV has none."""
    url = OSV_URL + urllib.parse.quote(advisory_id, safe="")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=10) as response:
                record = json.load(response)
            return (record.get("database_specific") or {}).get("severity")
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
        except (OSError, ValueError):
            pass
        if attempt < 2:
            time.sleep(1 + attempt)
    return None


def highest_severity(ids: list[str], lookup: Callable[[str], str | None]) -> str | None:
    """The most serious known severity among an advisory's ID and aliases."""
    known = [s.upper() for s in map(lookup, ids) if s and s.upper() in LEVELS]
    return max(known, key=LEVELS.__getitem__, default=None)


def check(report: dict, lookup: Callable[[str], str | None] = osv_severity) -> int:
    """Print one annotation per finding. Returns the number that must fail."""
    blocking = 0
    vulns = report["vulnerabilities"]
    with ThreadPoolExecutor(max_workers=8) as pool:
        severities = list(
            pool.map(lambda v: highest_severity([v["id"], *v["aliases"]], lookup), vulns)
        )
    for vuln, severity in zip(vulns, severities, strict=True):
        package = vuln["dependency"]
        blocks = severity is None or LEVELS[severity] >= BLOCKING_LEVEL
        blocking += blocks
        fix = ", ".join(vuln["fix_versions"]) or "none yet"
        print(
            f"::{'error' if blocks else 'warning'} title=Python advisory::"
            f"{package['name']} {package['version']}: {vuln['id']}, "
            f"severity {(severity or 'unknown').lower()}, fixed in: {fix}"
        )
    for project in report["adverse_statuses"]:
        blocks = project["status"] not in WARNING_STATUSES
        blocking += blocks
        print(
            f"::{'error' if blocks else 'warning'} title=Python package status::"
            f"{project['name']} is {project['status']}"
        )
    print(
        f"{len(report['vulnerabilities'])} advisories, "
        f"{len(report['adverse_statuses'])} package statuses, {blocking} blocking"
    )
    return blocking


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(1 if check(json.loads(Path(sys.argv[1]).read_text())) else 0)
