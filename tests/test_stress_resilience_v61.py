from __future__ import annotations

import json
import random
from pathlib import Path

import pycountry

import main
from country_utils import resolve_country


def make_creator(index: int, tier: str = "Low", *, email: str | None = None, name: str | None = None) -> main.CreatorRecord:
    creator_name = name or f"Creator {index}"
    username = f"creator{index}"
    followers = 250_000 if tier == "Low" else 1_200_000 if tier == "Mid" else 2_500_001
    profile = {
        "platform": "YouTube",
        "username": username,
        "platform_id": f"channel-{index}",
        "url": f"https://www.youtube.com/@{username}",
    }
    return main.CreatorRecord(
        creator_key=f"key-{index}",
        creator_name=creator_name,
        country_code="AE",
        base_country="United Arab Emirates",
        origin_country="Unknown / manual review",
        country_confidence="Confirmed from independent public evidence",
        country_sources=2,
        primary_platform="YouTube",
        primary_followers=followers,
        tier=tier,
        niche="Gaming — PC/console gameplay and streaming",
        language="Arabic / mixed",
        identity_confidence=90,
        content_status="Pass",
        human_presence_score=90,
        activity_status="Active",
        last_post_at="2026-07-01T00:00:00+00:00",
        business_email=email or f"creator{index}@example.com",
        email_verification="Verified from 2+ independent public sources; domain has MX",
        email_sources=2,
        availability_public="Open (public business inquiry signal)",
        availability_confirmed="Unknown",
        collaboration_status="Not contacted",
        lead_score=90,
        record_status="Outreach Ready",
        review_notes="",
        youtube_url=f"https://www.youtube.com/@{username}",
        youtube_followers=followers,
        checked_at=main.now_iso(),
        profiles_json=json.dumps([profile]),
        country_evidence_json="[]",
        email_evidence_json="[]",
    )


def mixed_case(value: str, seed: int) -> str:
    rng = random.Random(seed)
    return "".join(ch.upper() if rng.random() > 0.5 else ch.lower() for ch in value)


def test_default_country_aliases_survive_1000_case_variations():
    aliases = [("uae", "AE"), ("qatar", "QA"), ("ksa", "SA")]
    for index in range(1000):
        raw, expected = aliases[index % len(aliases)]
        assert resolve_country(mixed_case(raw, index)).code == expected


def test_first_150_iso_countries_resolve_by_alpha_codes():
    countries = list(pycountry.countries)[:150]
    for country in countries:
        assert resolve_country(country.alpha_2.lower()).code == country.alpha_2
        assert resolve_country(country.alpha_3.lower()).code == country.alpha_2


def test_dedupes_1000_candidates_without_losing_market_evidence():
    candidates = []
    markets = ["AE", "SA", "QA"]
    for index in range(1000):
        username = f"creator{index % 100}"
        market = markets[index % 3]
        candidates.append(main.Candidate(
            platform="YouTube",
            url=f"https://www.youtube.com/@{username}",
            username=username,
            expected_country=market,
            expected_countries=[market],
            discovery_source="stress",
            discovery_text=market,
        ))
    merged = main.dedupe_candidates(candidates)
    assert len(merged) == 100
    assert all(set(item.expected_countries) == {"AE", "SA", "QA"} for item in merged)


def test_selection_handles_500_creator_batch_with_exact_minimum_low_share():
    creators = [make_creator(i, "Low") for i in range(400)]
    creators += [make_creator(1000 + i, "Mid") for i in range(200)]
    selected, warnings = main.select_exact_batch(creators, 500)
    assert len(selected) == 500
    assert sum(item.tier == "Low" for item in selected) == 325
    assert sum(item.tier in {"Mid", "High"} for item in selected) == 175
    assert not any("shortage" in warning.lower() for warning in warnings)


def test_shared_agency_email_does_not_block_another_creator_selection():
    first = make_creator(1, "Low", email="talent@agency.example", name="Alpha Creator")
    second = make_creator(2, "Low", email="talent@agency.example", name="Bravo Creator")
    fillers = [make_creator(10 + i, "Low") for i in range(10)]
    fillers += [make_creator(100 + i, "Mid") for i in range(5)]
    excluded = main.creator_fingerprints(first)
    selected, _ = main.select_exact_batch([second] + fillers, 5, excluded)
    assert second.creator_key in {item.creator_key for item in selected}


def test_database_repeated_identity_upsert_stays_single_row(tmp_path: Path):
    db = main.Database(tmp_path / "stress.db")
    for index in range(200):
        item = make_creator(index)
        # Simulate unstable generated keys while platform identity stays fixed.
        item.creator_key = f"unstable-{index}"
        item.creator_name = "Stable Creator"
        item.youtube_url = "https://www.youtube.com/@stablecreator"
        item.profiles_json = json.dumps([{
            "platform": "YouTube", "username": "stablecreator",
            "platform_id": "stable-channel", "url": item.youtube_url,
        }])
        db.upsert_creator(item)
    rows = db.creator_rows()
    assert len(rows) == 1
    db.close()


def test_contact_deduplication_handles_large_repeated_evidence_set():
    evidence = []
    for index in range(500):
        evidence.append(main.ContactEvidence(
            contact_type="Email",
            value="business@example.com",
            source_url="https://creator.example/contact" if index % 2 else "https://youtube.com/@creator",
            source_type="Official public contact",
            platform="YouTube" if index % 2 == 0 else "",
            actionable=True,
            business_signal=True,
        ))
    result = main.dedupe_contacts(evidence)
    assert len(result) == 2


def test_creator_without_verified_country_never_passes_even_under_load():
    profiles = []
    for index in range(100):
        item = main.ProfileRecord(
            platform="YouTube",
            username=f"unverified{index}",
            url=f"https://youtube.com/@unverified{index}",
            display_name=f"Unverified {index}",
            followers=300_000,
            activity_status="Active",
            content_status="Pass",
            human_presence_score=90,
            inspection_status="OK",
            checked_at=main.now_iso(),
        )
        item.contact_evidence = [main.ContactEvidence(
            "Contact form", f"https://creator{index}.example/contact",
            f"https://creator{index}.example/contact", "Official website contact page",
            "", True, True,
        )]
        profiles.append(item)
    creators = [main.aggregate_creator([item]) for item in profiles]
    assert all(item.record_status == "Needs Review" for item in creators)
    assert all(not item.base_country for item in creators)
