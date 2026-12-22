"""Which Python advisories fail the dependency audit, and which only warn."""

import io
import json
import urllib.error

import pytest

from scripts import check_audit_severity as audit


def _report(*vulns: tuple[str, list[str]], statuses: tuple[str, ...] = ()) -> dict:
    return {
        "vulnerabilities": [
            {
                "dependency": {"name": "example", "version": "2.0"},
                "id": i,
                "aliases": a,
                "fix_versions": [],
            }
            for i, a in vulns
        ],
        "adverse_statuses": [{"name": "example", "status": s} for s in statuses],
    }


@pytest.mark.parametrize(
    ("severity", "blocking", "level"),
    [
        ("LOW", 0, "warning"),
        ("MODERATE", 0, "warning"),
        ("HIGH", 1, "error"),
        ("CRITICAL", 1, "error"),
        (None, 1, "error"),
        ("SOMETHING-NEW", 1, "error"),
    ],
)
def test_severity_decides_between_warning_and_failure(capsys, severity, blocking, level):
    assert audit.check(_report(("CVE-1", [])), lambda _: severity) == blocking
    assert capsys.readouterr().out.startswith(f"::{level} title=Python advisory::example 2.0")


def test_highest_severity_among_aliases_wins():
    severities = {"PYSEC-1": None, "CVE-1": "LOW", "GHSA-1": "HIGH"}
    assert audit.check(_report(("PYSEC-1", ["CVE-1", "GHSA-1"])), severities.get) == 1


def test_a_moderate_advisory_does_not_hide_a_critical_one():
    severities = {"CVE-1": "MODERATE", "CVE-2": "CRITICAL"}
    assert audit.check(_report(("CVE-1", []), ("CVE-2", [])), severities.get) == 1


def test_clean_report_passes():
    assert audit.check(_report(), lambda _: None) == 0


@pytest.mark.parametrize(
    ("status", "blocking"),
    [("archived", 0), ("deprecated", 0), ("quarantined", 1), ("something-new", 1)],
)
def test_package_status(status, blocking):
    assert audit.check(_report(statuses=(status,)), lambda _: None) == blocking


def test_lookup_reads_github_severity_and_fails_closed(monkeypatch):
    monkeypatch.setattr(audit.time, "sleep", lambda _: None)
    record = json.dumps({"database_specific": {"severity": "MODERATE"}}).encode()
    monkeypatch.setattr(audit.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(record))
    assert audit.osv_severity("GHSA-1") == "MODERATE"

    calls = []

    def unavailable(url, **kwargs):
        calls.append(url)
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(audit.urllib.request, "urlopen", unavailable)
    assert audit.osv_severity("GHSA-1") is None
    assert len(calls) == 3
