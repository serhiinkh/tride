"""Which services may reach the internet. See "Network" in the cloud docs."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAIN = (ROOT / "infra/terraform/environments/dev/main.tf").read_text()


def block(name: str) -> str:
    match = re.search(rf'^module "{name}" {{.*?^}}', MAIN, re.S | re.M)
    assert match is not None
    return match.group()


def test_only_private_inference_closes_the_way_out() -> None:
    rule = 'var.use_private_inference ? "ALL_TRAFFIC" : "PRIVATE_RANGES_ONLY"'
    assert re.search(rf"vpc_egress += {re.escape(rule)}", MAIN)
    for name in ("api", "agents", "worker"):
        assert re.search(r"vpc_egress += local.vpc_egress", block(name)), name


def test_parse_stays_closed_and_web_has_no_way_to_the_database() -> None:
    # Without its own setting, a service sends everything through the private network.
    assert "vpc_network" in block("parse")
    assert "vpc_egress" not in block("parse")
    assert "vpc_network" not in block("web")
