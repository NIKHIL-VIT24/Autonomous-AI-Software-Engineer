"""Canonical, analyzer-independent finding model and normalization utilities."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import math
import re
from typing import Any, Iterable, Mapping


SEVERITIES = {"critical", "high", "medium", "low", "informational"}
STATUSES = {"confirmed", "unconfirmed", "informational"}
PROJECT_ID_RE = re.compile(r"^[0-9a-fA-F]{8}$")


@dataclass
class Finding:
    """Normalized finding; optional context is represented as None."""

    finding_id: str
    project_id: str
    source: str
    severity: str
    title: str
    description: str
    file_path: str | None = None
    package_name: str | None = None
    line_number: int | None = None
    location: str | None = None
    evidence: list[Any] = field(default_factory=list)
    recommendation: str = ""
    confidence: float | None = None
    status: str = "unconfirmed"
    contributing_checks: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "finding_id": self.finding_id,
            "project_id": self.project_id,
            "source": self.source,
            "severity": self.severity,
            "title": self.title,
            "description": self.description,
            "file_path": self.file_path,
            "package_name": self.package_name,
            "line_number": self.line_number,
            "location": self.location,
            "evidence": self.evidence,
            "recommendation": self.recommendation,
            "confidence": self.confidence,
            "status": self.status,
            "contributing_checks": self.contributing_checks,
        }


def _text(value: Any, field_name: str, *, required: bool = True) -> str | None:
    if value is None and not required:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string.")
    normalized = value.strip()
    if required and not normalized:
        raise ValueError(f"{field_name} must not be empty.")
    if not normalized:
        return None
    return normalized


def _json_value(value: Any) -> Any:
    try:
        return json.loads(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False))
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("evidence must contain JSON-compatible values.") from exc


def _normalize_evidence(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    return [_json_value(value)]


def _evidence_key(evidence: list[Any]) -> str:
    """Comparison key: insensitive to whitespace/case in textual evidence."""
    def normalize(item: Any) -> Any:
        if isinstance(item, str):
            return " ".join(item.split()).casefold()
        if isinstance(item, list):
            return [normalize(part) for part in item]
        if isinstance(item, dict):
            return {key: normalize(val) for key, val in sorted(item.items())}
        return item
    normalized = [normalize(item) for item in evidence]
    normalized.sort(key=lambda item: json.dumps(item, sort_keys=True, ensure_ascii=False, separators=(",", ":")))
    return json.dumps(normalized, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _location_key(item: Mapping[str, Any]) -> tuple[Any, ...]:
    path = item.get("file_path")
    normalized_path = path.replace("\\", "/").strip() if path else None
    if normalized_path:
        while normalized_path.startswith("./"):
            normalized_path = normalized_path[2:]
    package = item.get("package_name")
    return (normalized_path, package.casefold() if package else None,
            item.get("line_number"), " ".join((item.get("location") or "").split()).casefold())


def _stable_id(project_id: str, evidence: list[Any], location: tuple[Any, ...], fallback: str) -> str:
    identity = {"project_id": project_id, "evidence": _evidence_key(evidence),
                "location": location, "fallback": fallback if not evidence else ""}
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:24]
    return f"finding-{digest}"


def normalize_finding(data: Finding | Mapping[str, Any]) -> dict[str, Any]:
    """Validate a mapping and return a canonical, JSON-friendly finding."""
    if isinstance(data, Finding):
        data = data.to_dict()
    if not isinstance(data, Mapping):
        raise ValueError("finding must be a mapping.")

    project_id = _text(data.get("project_id"), "project_id")
    if not PROJECT_ID_RE.fullmatch(project_id or ""):
        raise ValueError("project_id must contain exactly eight hexadecimal characters.")
    project_id = project_id.lower()

    source = _text(data.get("source", data.get("source_check")), "source")
    severity_value = _text(data.get("severity"), "severity")
    severity = severity_value.casefold()
    if severity not in SEVERITIES:
        raise ValueError("severity must be critical, high, medium, low, or informational.")
    status_value = _text(data.get("status", "unconfirmed"), "status")
    status = status_value.casefold()
    if status not in STATUSES:
        raise ValueError("status must be confirmed, unconfirmed, or informational.")

    title = _text(data.get("title"), "title")
    description = _text(data.get("description"), "description")
    recommendation = _text(data.get("recommendation", ""), "recommendation", required=False) or ""
    file_path = _text(data.get("file_path"), "file_path", required=False)
    if file_path is not None:
        file_path = file_path.replace("\\", "/")
        while file_path.startswith("./"):
            file_path = file_path[2:]
    package_name = _text(data.get("package_name"), "package_name", required=False)
    location = _text(data.get("location"), "location", required=False)
    line_number = data.get("line_number")
    if line_number is not None and (isinstance(line_number, bool) or not isinstance(line_number, int) or line_number < 1):
        raise ValueError("line_number must be a positive integer when provided.")
    if file_path is not None and package_name is not None:
        raise ValueError("provide file_path or package_name, not both.")

    confidence = data.get("confidence")
    if confidence is not None:
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not math.isfinite(confidence) or not 0 <= confidence <= 1:
            raise ValueError("confidence must be a finite number from 0 to 1.")
        confidence = float(confidence)

    evidence = _normalize_evidence(data.get("evidence"))
    raw_checks = data.get("contributing_checks", [source])
    if isinstance(raw_checks, str):
        raw_checks = [raw_checks]
    if not isinstance(raw_checks, (list, tuple)):
        raise ValueError("contributing_checks must be a string or list of strings.")
    checks = []
    for check in raw_checks:
        normalized_check = _text(check, "contributing_checks[]")
        if normalized_check not in checks:
            checks.append(normalized_check)
    if not checks:
        checks = [source]

    result = {
        "finding_id": "", "project_id": project_id, "source": source,
        "severity": severity, "title": title, "description": description,
        "file_path": file_path, "package_name": package_name,
        "line_number": line_number, "location": location, "evidence": evidence,
        "recommendation": recommendation, "confidence": confidence,
        "status": status, "contributing_checks": checks,
    }
    result["finding_id"] = _stable_id(project_id, evidence, _location_key(result), title.casefold())
    return result


def deduplicate_findings(findings: Iterable[Finding | Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Merge only when nonempty normalized evidence and location both match."""
    merged: list[dict[str, Any]] = []
    indexes: dict[tuple[str, tuple[Any, ...]], int] = {}
    for raw in findings:
        finding = normalize_finding(raw)
        evidence_key = _evidence_key(finding["evidence"])
        key = (evidence_key, _location_key(finding))
        index = indexes.get(key) if finding["evidence"] else None
        if index is None:
            if finding["evidence"]:
                indexes[key] = len(merged)
            merged.append(finding)
            continue

        target = merged[index]
        for check in finding["contributing_checks"]:
            if check not in target["contributing_checks"]:
                target["contributing_checks"].append(check)
        for evidence in finding["evidence"]:
            if evidence not in target["evidence"]:
                target["evidence"].append(evidence)
        if target["confidence"] is None:
            target["confidence"] = finding["confidence"]
        elif finding["confidence"] is not None:
            target["confidence"] = max(target["confidence"], finding["confidence"])
        if target["status"] != "confirmed" and finding["status"] == "confirmed":
            target["status"] = "confirmed"
        severity_order = {"informational": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
        if severity_order[finding["severity"]] > severity_order[target["severity"]]:
            target["severity"] = finding["severity"]
    return merged

