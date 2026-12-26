"""JSON-LD / structured-data validation for SEO and AI-search readiness."""

from __future__ import annotations

import json
from typing import Any

LOCAL_BUSINESS_TYPES: frozenset[str] = frozenset(
    {
        "LocalBusiness",
        "Plumber",
        "RoofingContractor",
        "Electrician",
        "HomeAndConstructionBusiness",
        "ProfessionalService",
        "HealthAndBeautyBusiness",
        "Dentist",
        "LegalService",
        "AccountingService",
        "AutoRepair",
        "GeneralContractor",
        "HVACBusiness",
        "Store",
        "Restaurant",
        "MedicalBusiness",
        "MedicalClinic",
        "RealEstateAgent",
    }
)

# A ProfessionalService may publish no phone number, so it only needs
# name, url and address. Other local-business types also need telephone.
PROFESSIONAL_SERVICE_FIELDS: tuple[str, ...] = ("name", "url", "address")
LOCAL_BUSINESS_FIELDS: tuple[str, ...] = ("name", "url", "telephone", "address")

# Other schema.org types commonly used for SEO / AI-search visibility.
OTHER_TYPE_FIELDS: dict[str, tuple[str, ...]] = {
    "Organization": ("name", "url"),
    "Person": ("name",),
    "FAQPage": ("mainEntity",),
    "WebSite": ("name", "url"),
    "ProfilePage": ("mainEntity",),
}

SUPPORTED_TYPES: frozenset[str] = LOCAL_BUSINESS_TYPES | frozenset(OTHER_TYPE_FIELDS)


def _normalise_type(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    for prefix in ("https://schema.org/", "http://schema.org/", "schema:"):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix) :]
    return cleaned or None


def _types_of(node: dict[str, Any]) -> list[str]:
    raw = node.get("@type")
    values = raw if isinstance(raw, list) else [raw]
    return [t for t in (_normalise_type(v) for v in values) if t is not None]


def _is_empty(value: object) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, dict)):
        return len(value) == 0
    return False


def _check_faq(node: dict[str, Any], label: str, errors: list[str]) -> None:
    entities = node.get("mainEntity")
    if _is_empty(entities):
        return
    items = entities if isinstance(entities, list) else [entities]
    for i, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            errors.append(f"{label} FAQPage mainEntity #{i} is not an object")
            continue
        if _is_empty(item.get("name")):
            errors.append(f"{label} FAQPage question #{i} missing 'name'")
        answer = item.get("acceptedAnswer")
        if _is_empty(answer):
            errors.append(f"{label} FAQPage question #{i} missing 'acceptedAnswer'")
        elif isinstance(answer, dict) and _is_empty(answer.get("text")):
            errors.append(f"{label} FAQPage question #{i} acceptedAnswer missing 'text'")


def _validate_node(
    node: dict[str, Any], label: str, errors: list[str], detected: list[str]
) -> bool:
    types = _types_of(node)
    if not types:
        errors.append(f"{label} missing @type")
        return False
    found_local = False
    for t in types:
        detected.append(t)
        if t in LOCAL_BUSINESS_TYPES:
            found_local = True
            required = (
                PROFESSIONAL_SERVICE_FIELDS if t == "ProfessionalService" else LOCAL_BUSINESS_FIELDS
            )
            for req in required:
                if _is_empty(node.get(req)):
                    errors.append(f"JSON-LD {t} missing required field '{req}'")
        elif t in OTHER_TYPE_FIELDS:
            for req in OTHER_TYPE_FIELDS[t]:
                if _is_empty(node.get(req)):
                    errors.append(f"JSON-LD {t} missing required field '{req}'")
            if t == "FAQPage":
                _check_faq(node, label, errors)
    return found_local


def validate_jsonld_blocks(
    blocks: list[str],
    require_local_business: bool = False,
) -> tuple[bool, list[str], list[str]]:
    """Parse JSON-LD blocks and verify schema.org essentials.

    Returns ``(valid, errors, detected_types)``. Supports top-level objects,
    arrays of objects and ``@graph`` containers.
    """
    errors: list[str] = []
    detected: list[str] = []

    if not blocks:
        if require_local_business:
            errors.append("No JSON-LD <script type='application/ld+json'> blocks found")
        return (len(errors) == 0), errors, detected

    found_local_business = False
    for idx, raw in enumerate(blocks, start=1):
        label = f"JSON-LD block #{idx}"
        try:
            parsed: Any = json.loads(raw)
        except json.JSONDecodeError as exc:
            errors.append(f"{label} invalid JSON: {exc.msg}")
            continue

        if isinstance(parsed, dict) and isinstance(parsed.get("@graph"), list):
            if "@context" not in parsed:
                errors.append(f"{label} missing @context")
            nodes: list[Any] = list(parsed["@graph"])
            root_has_context = "@context" in parsed
        else:
            nodes = list(parsed) if isinstance(parsed, list) else [parsed]
            root_has_context = False

        for node in nodes:
            if not isinstance(node, dict):
                errors.append(f"{label} contains non-object node")
                continue
            if not root_has_context and "@context" not in node:
                errors.append(f"{label} missing @context")
            if _validate_node(node, label, errors, detected):
                found_local_business = True

    if require_local_business and not found_local_business:
        errors.append("No LocalBusiness (or recognised subtype) JSON-LD node found")

    return (len(errors) == 0), errors, detected
