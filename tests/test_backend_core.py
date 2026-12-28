import json
from pathlib import Path

import main
from country_utils import resolve_countries, runtime_country_registry


def creator(name: str, key: str, tier: str, email: str, platform: str = "YouTube") -> main.CreatorRecord:
    profile = {
        "platform": platform,
        "username": name.lower(),
        "platform_id": name.lower() + "_id",
    }
    return main.CreatorRecord(
        creator_key=key,
        creator_name=name,
        country_code="AE",
        base_country="United Arab Emirates",
        origin_country="Unknown / manual review",
        country_confidence="Confirmed from 2+ independent public sources",
        country_sources=2,
        primary_platform=platform,
        primary_followers=300_000 if tier == "Low" else 1_200_000,
        tier=tier,
        niche="Gaming — PC/console gameplay and livestreaming",
        language="Arabic",
        identity_confidence=90,
        content_status="Pass",
        human_presence_score=80,
        activity_status="Active",
        last_post_at="2026-07-01T00:00:00+00:00",
        business_email=email,
        email_verification="Verified from 2+ independent public sources; domain has MX",
        email_sources=2,
        availability_public="Open (public business inquiry signal)",
        availability_confirmed="Unknown",
        collaboration_status="Not contacted",
        lead_score=90,
        record_status="Outreach Ready",
        review_notes="",
        youtube_url=f"https://youtube.com/@{name.lower()}" if platform == "YouTube" else "",
        instagram_url=f"https://instagram.com/{name.lower()}" if platform == "Instagram" else "",
        tiktok_url="",
        twitch_url="",
        website_url="",
        youtube_followers=300_000 if platform == "YouTube" else None,
        instagram_followers=300_000 if platform == "Instagram" else None,
        tiktok_followers=None,
        twitch_followers=None,
        checked_at="2026-07-10T00:00:00+00:00",
        profiles_json=json.dumps([profile]),
        country_evidence_json="[]",
        email_evidence_json="[]",
    )


def test_country_signal_uses_word_boundaries():
    specs = resolve_countries("Oman")
    main.APPROVED_COUNTRIES.clear()
    main.APPROVED_COUNTRIES.update(runtime_country_registry(specs))
    assert main.country_evidence_from_text("A woman creator", "x", "test") == []
    assert main.country_evidence_from_text("An Oman creator", "x", "test")[0].value == "OM"


def test_exact_65_percent_quota():
    creators = [creator(f"Low{i}", f"l{i}", "Low", f"low{i}@example.com") for i in range(40)]
    creators += [creator(f"Mid{i}", f"m{i}", "Mid", f"mid{i}@example.com") for i in range(25)]
    selected, warnings = main.select_exact_batch(creators, 50)
    assert len(selected) == 50
    assert sum(item.tier == "Low" for item in selected) == 33
    assert sum(item.tier in {"Mid", "High"} for item in selected) == 17


def test_duplicate_fingerprint_blocks_same_creator_even_if_key_changes():
    original = creator("SameName", "old-key", "Low", "same@example.com")
    replacement = creator("SameName", "new-key", "Low", "same@example.com")
    fillers = [creator(f"Low{i}", f"l{i}", "Low", f"low{i}@example.com") for i in range(40)]
    fillers += [creator(f"Mid{i}", f"m{i}", "Mid", f"mid{i}@example.com") for i in range(20)]
    excluded = main.creator_fingerprints(original)
    selected, _ = main.select_exact_batch([replacement] + fillers, 50, excluded)
    assert replacement.creator_key not in {item.creator_key for item in selected}


def test_database_persists_selected_fingerprints(tmp_path: Path):
    db = main.Database(tmp_path / "test.db")
    run_id = db.start_run()
    item = creator("Stored", "stored-key", "Low", "stored@example.com")
    db.record_selections(run_id, [item])
    fingerprints = db.previous_selected_fingerprints()
    assert "contact_identity:stored:stored@example.com" in fingerprints
    assert any(value.startswith("profile:youtube:stored") for value in fingerprints)
    db.close()


def test_profile_cache_round_trip(tmp_path: Path):
    db = main.Database(tmp_path / "cache.db")
    profile = main.ProfileRecord(
        platform="Instagram",
        username="cached_creator",
        url="https://instagram.com/cached_creator",
        display_name="Cached Creator",
        followers=250000,
        inspection_status="OK",
        country_evidence=[main.Evidence("AE", "https://instagram.com/cached_creator", "Instagram biography", "Instagram")],
        email_evidence=[main.Evidence("creator@example.com", "https://instagram.com/cached_creator", "Instagram biography", "Instagram")],
        checked_at=main.now_iso(),
    )
    db.upsert_profile(profile)
    cached = db.get_cached_profile("Instagram", "CACHED_CREATOR")
    assert cached is not None
    assert cached.followers == 250000
    assert isinstance(cached.country_evidence[0], main.Evidence)
    db.close()


def test_tier_boundaries_match_business_rules():
    assert main.tier_for_followers(99_999) == "Below minimum"
    assert main.tier_for_followers(100_000) == "Low"
    assert main.tier_for_followers(799_999) == "Low"
    assert main.tier_for_followers(800_000) == "Mid"
    assert main.tier_for_followers(2_000_000) == "Mid"
    assert main.tier_for_followers(2_000_001) == "High"


def test_youtube_shorts_only_is_rejected():
    _, status, notes, short_ratio = main.content_quality(
        "YouTube",
        [f"Original short {index}" for index in range(10)],
        ["Human creator commentary"] * 10,
        [30] * 10,
        linked_social_count=2,
        display_name="Real Creator",
        face_ratio=0.8,
    )
    assert status == "Rejected"
    assert short_ratio == 1.0
    assert "short-form only" in notes


def test_ai_repost_signals_do_not_pass_as_original():
    _, status, notes, _ = main.content_quality(
        "Instagram",
        ["AI generated compilation"],
        ["faceless automation and reupload clips"],
        [],
        linked_social_count=0,
        display_name="Clip Farm",
        face_ratio=0.0,
    )
    assert status in {"Rejected", "Needs Review"}
    assert "suspicious terms" in notes


def test_social_profile_parsing_rejects_or_canonicalizes_content_urls():
    assert main.parse_social_url("https://www.instagram.com/reel/abc") is None
    video_parsed = main.parse_social_url("https://www.tiktok.com/@creator/video/123")
    assert video_parsed == ("TikTok", "creator", "https://www.tiktok.com/@creator")
    parsed = main.parse_social_url("https://www.tiktok.com/@creator")
    assert parsed and parsed[0] == "TikTok" and parsed[1] == "creator"


def test_public_and_confirmed_availability_are_separate_fields():
    item = creator("Available", "available-key", "Low", "available@example.com")
    assert item.availability_public.startswith("Open")
    assert item.availability_confirmed == "Unknown"


def test_mid_high_shortage_is_filled_with_extra_low_without_dropping_ratio():
    creators = [creator(f"LowFill{i}", f"lf{i}", "Low", f"lf{i}@example.com") for i in range(60)]
    creators += [creator(f"MidFill{i}", f"mf{i}", "Mid", f"mf{i}@example.com") for i in range(5)]
    selected, _ = main.select_exact_batch(creators, 50)
    assert len(selected) == 50
    assert sum(item.tier == "Low" for item in selected) == 45
    assert sum(item.tier == "Mid" for item in selected) == 5


def test_low_shortage_never_drops_selected_ratio_below_65_percent():
    creators = [creator(f"ShortLow{i}", f"sl{i}", "Low", f"sl{i}@example.com") for i in range(20)]
    creators += [creator(f"ManyMid{i}", f"mm{i}", "Mid", f"mm{i}@example.com") for i in range(100)]
    selected, _ = main.select_exact_batch(creators, 50)
    assert len(selected) == 30
    low_share = sum(item.tier == "Low" for item in selected) / len(selected)
    assert low_share >= 0.65
