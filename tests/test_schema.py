from __future__ import annotations

import json

from site_qa.schema import SUPPORTED_TYPES, validate_jsonld_blocks


def _block(obj: object) -> str:
    return json.dumps(obj)


def test_professional_service_does_not_require_telephone() -> None:
    block = _block(
        {
            "@context": "https://schema.org",
            "@graph": [
                {
                    "@type": "ProfessionalService",
                    "name": "Example Consultancy",
                    "url": "https://example.com",
                    "address": {"@type": "PostalAddress", "addressCountry": "GB"},
                }
            ],
        }
    )
    ok, errors, types = validate_jsonld_blocks([block], require_local_business=True)
    assert ok is True
    assert errors == []
    assert "ProfessionalService" in types


def test_professional_service_still_requires_name_url_address() -> None:
    block = _block({"@context": "https://schema.org", "@type": "ProfessionalService", "name": "X"})
    ok, errors, _ = validate_jsonld_blocks([block])
    assert ok is False
    assert "JSON-LD ProfessionalService missing required field 'url'" in errors
    assert "JSON-LD ProfessionalService missing required field 'address'" in errors
    assert not any("telephone" in e for e in errors)


def test_other_local_business_requires_telephone() -> None:
    block = _block(
        {
            "@context": "https://schema.org",
            "@type": "Dentist",
            "name": "Example Dental",
            "url": "https://example.com",
            "address": {"@type": "PostalAddress"},
        }
    )
    ok, errors, _ = validate_jsonld_blocks([block])
    assert ok is False
    assert "JSON-LD Dentist missing required field 'telephone'" in errors


def test_graph_unwrapping_detects_local_business() -> None:
    block = _block(
        {
            "@context": "https://schema.org",
            "@graph": [
                {"@type": "Person", "name": "Alex Example"},
                {
                    "@type": "LocalBusiness",
                    "name": "Example Shop",
                    "url": "https://example.com",
                    "telephone": "example-phone",
                    "address": {"@type": "PostalAddress"},
                },
            ],
        }
    )
    ok, errors, types = validate_jsonld_blocks([block], require_local_business=True)
    assert ok is True, errors
    assert types == ["Person", "LocalBusiness"]


def test_supported_types_include_required_set() -> None:
    for t in (
        "LocalBusiness",
        "ProfessionalService",
        "Organization",
        "Person",
        "FAQPage",
        "WebSite",
        "ProfilePage",
    ):
        assert t in SUPPORTED_TYPES


def test_organization_person_website_profilepage_fields() -> None:
    good = _block(
        {
            "@context": "https://schema.org",
            "@graph": [
                {"@type": "Organization", "name": "Org", "url": "https://example.com"},
                {"@type": "Person", "name": "Alex Example"},
                {"@type": "WebSite", "name": "Site", "url": "https://example.com"},
                {"@type": "ProfilePage", "mainEntity": {"@type": "Person", "name": "Alex"}},
            ],
        }
    )
    ok, errors, types = validate_jsonld_blocks([good])
    assert ok is True, errors
    assert set(types) == {"Organization", "Person", "WebSite", "ProfilePage"}

    bad = _block(
        {
            "@context": "https://schema.org",
            "@graph": [
                {"@type": "Organization", "name": "Org"},
                {"@type": "Person"},
                {"@type": "WebSite", "name": "Site"},
                {"@type": "ProfilePage"},
            ],
        }
    )
    ok, errors, _ = validate_jsonld_blocks([bad])
    assert ok is False
    assert "JSON-LD Organization missing required field 'url'" in errors
    assert "JSON-LD Person missing required field 'name'" in errors
    assert "JSON-LD WebSite missing required field 'url'" in errors
    assert "JSON-LD ProfilePage missing required field 'mainEntity'" in errors


def test_faqpage_questions_validated() -> None:
    good = _block(
        {
            "@context": "https://schema.org",
            "@type": "FAQPage",
            "mainEntity": [
                {
                    "@type": "Question",
                    "name": "Do you offer quotes?",
                    "acceptedAnswer": {"@type": "Answer", "text": "Yes."},
                }
            ],
        }
    )
    assert validate_jsonld_blocks([good])[0] is True

    bad = _block(
        {
            "@context": "https://schema.org",
            "@type": "FAQPage",
            "mainEntity": [{"@type": "Question", "name": "Q?"}, {"@type": "Question"}],
        }
    )
    ok, errors, _ = validate_jsonld_blocks([bad])
    assert ok is False
    assert any("question #1 missing 'acceptedAnswer'" in e for e in errors)
    assert any("question #2 missing 'name'" in e for e in errors)


def test_invalid_json_missing_context_and_type() -> None:
    ok, errors, _ = validate_jsonld_blocks(["{ nope"])
    assert ok is False and "invalid JSON" in errors[0]

    ok, errors, _ = validate_jsonld_blocks([_block({"@type": "Thing"})])
    assert ok is False and any("missing @context" in e for e in errors)

    ok, errors, _ = validate_jsonld_blocks([_block({"@context": "https://schema.org"})])
    assert ok is False and any("missing @type" in e for e in errors)


def test_top_level_array_and_schema_url_type() -> None:
    block = _block(
        [{"@context": "https://schema.org", "@type": "https://schema.org/Person", "name": "A"}]
    )
    ok, errors, types = validate_jsonld_blocks([block])
    assert ok is True, errors
    assert types == ["Person"]


def test_require_local_business_without_blocks() -> None:
    assert validate_jsonld_blocks([], require_local_business=False)[0] is True
    ok, errors, _ = validate_jsonld_blocks([], require_local_business=True)
    assert ok is False and "No JSON-LD" in errors[0]

    only_org = _block(
        {"@context": "https://schema.org", "@type": "Organization", "name": "O", "url": "u"}
    )
    ok, errors, _ = validate_jsonld_blocks([only_org], require_local_business=True)
    assert ok is False and any("No LocalBusiness" in e for e in errors)


def test_medical_clinic_recognised_as_local_business() -> None:
    block = json.dumps(
        {
            "@context": "https://schema.org",
            "@type": "MedicalClinic",
            "name": "Example Clinic",
            "url": "https://clinic.example.co.uk/",
            "telephone": "example-phone",
            "address": {"@type": "PostalAddress", "addressLocality": "Exampletown"},
        }
    )
    valid, errors, detected = validate_jsonld_blocks([block], require_local_business=True)
    assert valid is True
    assert errors == []
    assert "MedicalClinic" in detected
