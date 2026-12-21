"""The web CSP allows the inline theme script in index.html by hash. Editing
that script without updating the hash in nginx.conf would silently break the
theme bootstrap in production, so check they match."""

from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "apps" / "web"


def test_inline_scripts_in_index_html_are_allowed_by_csp_hash() -> None:
    html = (WEB / "index.html").read_text()
    nginx = (WEB / "nginx.conf").read_text()
    script_src = re.search(r'set \$csp_script "([^"]+)"', nginx).group(1)

    bodies = re.findall(r"<script>(.*?)</script>", html, re.S)
    assert bodies, "expected the inline theme script"
    for body in bodies:
        digest = base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
        assert f"'sha256-{digest}'" in script_src, (
            f"update the script hash in apps/web/nginx.conf to 'sha256-{digest}'"
        )


def test_script_src_has_no_unsafe_sources() -> None:
    nginx = (WEB / "nginx.conf").read_text()
    script_src = re.search(r'set \$csp_script "([^"]+)"', nginx).group(1)

    assert "'unsafe-inline'" not in script_src
    assert "'unsafe-eval'" not in script_src
    assert " * " not in f" {script_src} "


def test_no_third_party_hosts_in_csp() -> None:
    """The Drive folder browser replaced Google's Picker (SI-006), so the app
    page loads no third-party scripts, connections or frames."""
    nginx = (WEB / "nginx.conf").read_text()
    csp = re.search(r'add_header Content-Security-Policy "([^"]+)"', nginx).group(1)

    assert "https://" not in csp
    assert "https://" not in re.search(r'set \$csp_script "([^"]+)"', nginx).group(1)
    assert "frame-src 'none'" in csp
