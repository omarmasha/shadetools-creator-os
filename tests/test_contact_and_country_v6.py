from __future__ import annotations

import main


def setup_module():
    main.APPROVED_COUNTRIES.clear()
    main.APPROVED_COUNTRIES.update({
        "AE": {"name": "United Arab Emirates", "signals": ["uae", "dubai"], "search_names": ["United Arab Emirates"]},
        "SA": {"name": "Saudi Arabia", "signals": ["saudi", "riyadh"], "search_names": ["Saudi Arabia"]},
    })


def profile(platform: str = "YouTube") -> main.ProfileRecord:
    return main.ProfileRecord(
        platform=platform,
        username="creator",
        url=f"https://example.com/{platform.lower()}/creator",
        display_name="Creator Name",
        followers=250_000,
        activity_status="Active",
        content_status="Pass",
        human_presence_score=80,
        checked_at=main.now_iso(),
    )


def test_country_discovery_result_never_confirms_base():
    p = profile()
    p.country_evidence = [main.Evidence("AE", p.url, "Discovery result: UAE", "YouTube")]
    code, confidence, sources, _, _ = main.aggregate_country([p])
    assert code == ""
    assert confidence == "Not verified"
    assert sources == 0


def test_country_needs_two_independent_sources():
    p1 = profile("YouTube")
    p2 = profile("Instagram")
    p1.country_evidence = [main.Evidence("AE", p1.url, "YouTube official country field", "YouTube")]
    p2.country_evidence = [main.Evidence("AE", p2.url, "Instagram biography", "Instagram")]
    code, confidence, sources, _, basis = main.aggregate_country([p1, p2])
    assert code == "AE"
    assert confidence.startswith("Confirmed")
    assert sources == 2
    assert "YouTube official country field" in basis


def test_official_contact_form_is_contact_ready_without_email():
    p = profile()
    p.contact_evidence = [main.ContactEvidence(
        contact_type="Contact form",
        value="https://creator.example/contact",
        source_url="https://creator.example/contact",
        source_type="Official website contact page",
        actionable=True,
        business_signal=True,
    )]
    kind, value, url, verification, sources, ready, _ = main.aggregate_contact([p], "", "Not found", 0)
    assert kind == "Contact form"
    assert value.endswith("/contact")
    assert ready is True
    assert sources == 1
    assert "Official website" in verification


def test_email_requires_two_sources_for_ready():
    p = profile()
    p.contact_evidence = [main.ContactEvidence(
        contact_type="Email", value="creator@example.com", source_url=p.url,
        source_type="Official YouTube profile", platform="YouTube", actionable=True, business_signal=True,
    )]
    original = main.mailbox_domain_has_mx
    main.mailbox_domain_has_mx = lambda _email: True
    try:
        *_, ready, _ = main.aggregate_contact([p], "creator@example.com", "Single official", 1)
        assert ready is False
        p2 = profile("Instagram")
        p2.contact_evidence = [main.ContactEvidence(
            contact_type="Email", value="creator@example.com", source_url=p2.url,
            source_type="Official Instagram profile", platform="Instagram", actionable=True, business_signal=True,
        )]
        *_, ready2, _ = main.aggregate_contact([p, p2], "creator@example.com", "Verified", 2)
        assert ready2 is True
    finally:
        main.mailbox_domain_has_mx = original


def test_whatsapp_on_official_business_profile_is_ready():
    p = profile("Instagram")
    p.contact_evidence = [main.ContactEvidence(
        contact_type="WhatsApp", value="+971501234567", source_url=p.url,
        source_type="Official Instagram profile", platform="Instagram", actionable=True, business_signal=True,
    )]
    kind, _, _, _, _, ready, _ = main.aggregate_contact([p], "", "Not found", 0)
    assert kind == "WhatsApp"
    assert ready is True


def test_aggregate_creator_never_marks_unverified_country_outreach_ready():
    p = profile()
    p.contact_evidence = [main.ContactEvidence(
        contact_type="Contact form", value="https://creator.example/contact",
        source_url="https://creator.example/contact", source_type="Official website contact page",
        actionable=True, business_signal=True,
    )]
    result = main.aggregate_creator([p])
    assert result.base_country == ""
    assert result.record_status == "Needs Review"
    assert "Base country" in result.review_notes
