from __future__ import annotations

import json
from pathlib import Path

from openpyxl import load_workbook

import main
from app_state import AppStateStore
from desktop_api import DesktopAPI
from search_request import SearchRequest
from search_worker import SearchWorker


def profile(
    platform: str,
    username: str,
    name: str,
    *,
    platform_id: str = "",
    followers: int = 250_000,
) -> main.ProfileRecord:
    return main.ProfileRecord(
        platform=platform,
        username=username,
        platform_id=platform_id,
        url=main.canonical_profile_url(platform, username),
        display_name=name,
        followers=followers,
        activity_status="Active",
        last_post_at="2026-07-01T00:00:00+00:00",
        content_status="Pass",
        human_presence_score=85,
        inspection_status="OK",
        checked_at=main.now_iso(),
    )


def creator_record(key: str, username: str = "creator") -> main.CreatorRecord:
    profiles = [{
        "platform": "YouTube",
        "username": username,
        "platform_id": f"id-{username}",
        "url": f"https://www.youtube.com/@{username}",
    }]
    return main.CreatorRecord(
        creator_key=key,
        creator_name="Creator Name",
        country_code="",
        base_country="",
        origin_country="Unknown / manual review",
        country_confidence="Not verified",
        country_sources=0,
        primary_platform="YouTube",
        primary_followers=250_000,
        tier="Low",
        niche="Gaming — PC/console gameplay and streaming",
        language="Arabic / mixed",
        identity_confidence=85,
        content_status="Pass",
        human_presence_score=85,
        activity_status="Active",
        last_post_at="2026-07-01T00:00:00+00:00",
        business_email="",
        email_verification="Not found",
        email_sources=0,
        availability_public="Unknown",
        availability_confirmed="Unknown",
        collaboration_status="Not contacted",
        lead_score=70,
        record_status="Needs Review",
        review_notes="Country and contact missing",
        youtube_url=f"https://www.youtube.com/@{username}",
        youtube_followers=250_000,
        checked_at=main.now_iso(),
        profiles_json=json.dumps(profiles),
        country_evidence_json="[]",
        email_evidence_json="[]",
    )


def test_candidate_deduplication_preserves_all_search_markets():
    items = [
        main.Candidate("YouTube", "https://youtube.com/channel/x", username="x", expected_country="AE", expected_countries=["AE"]),
        main.Candidate("YouTube", "https://youtube.com/channel/x", username="x", expected_country="SA", expected_countries=["SA"]),
    ]
    merged = main.dedupe_candidates(items)
    assert len(merged) == 1
    assert merged[0].expected_countries == ["AE", "SA"]


def test_cached_profile_refresh_preserves_all_search_markets():
    saved = profile("YouTube", "creator", "Creator")
    saved.expected_country = "AE"
    saved.expected_countries = ["AE"]
    candidate = main.Candidate(
        "YouTube", saved.url, username="creator", expected_country="SA", expected_countries=["SA"]
    )
    refreshed = main.refresh_cached_profile(saved, candidate)
    assert refreshed.expected_countries == ["AE", "SA"]


def test_shared_agency_email_does_not_merge_unrelated_creators():
    a = profile("YouTube", "alpha", "Alpha Gaming")
    b = profile("Instagram", "bravo", "Bravo Beauty")
    for item in (a, b):
        item.contact_evidence.append(main.ContactEvidence(
            "Email", "talent@agency.example", item.url, f"Official {item.platform} profile", item.platform, True, True
        ))
    clusters = main.cluster_profiles([a, b])
    assert len(clusters) == 2


def test_matching_contact_and_identity_can_merge_same_creator():
    a = profile("YouTube", "omarcreator", "Omar Creator")
    b = profile("Instagram", "omar.creator", "Omar Creator")
    for item in (a, b):
        item.contact_evidence.append(main.ContactEvidence(
            "Email", "omar@example.com", item.url, f"Official {item.platform} profile", item.platform, True, True
        ))
    clusters = main.cluster_profiles([a, b])
    assert len(clusters) == 1


def test_two_country_sources_and_official_form_create_outreach_ready():
    main.APPROVED_COUNTRIES.clear()
    main.APPROVED_COUNTRIES.update({
        "AE": {"name": "United Arab Emirates", "signals": ["uae", "dubai"], "search_names": ["United Arab Emirates"]}
    })
    p = profile("YouTube", "verified", "Verified Creator")
    p.country_evidence = [
        main.Evidence("AE", p.url, "YouTube official country field", "YouTube"),
        main.Evidence("AE", "https://verified.example/about", "Official linked website", ""),
    ]
    p.contact_evidence = [
        main.ContactEvidence(
            "Contact form", "https://verified.example/contact", "https://verified.example/contact",
            "Official website contact page", "", True, True,
        )
    ]
    creator = main.aggregate_creator([p])
    assert creator.base_country == "United Arab Emirates"
    assert creator.primary_contact_type == "Contact form"
    assert creator.contact_ready is True
    assert creator.record_status == "Outreach Ready"


def test_identity_fingerprint_reuses_existing_creator_key(tmp_path: Path):
    db = main.Database(tmp_path / "creators.db")
    first = creator_record("old-generated-key", "sameprofile")
    db.upsert_creator(first)
    second = creator_record("new-generated-key", "sameprofile")
    db.upsert_creator(second)
    rows = db.creator_rows()
    assert len(rows) == 1
    assert rows[0]["creator_key"] == "old-generated-key"
    db.close()


def test_manual_country_and_contact_survive_future_automatic_upsert(tmp_path: Path):
    db_path = tmp_path / "creators.db"
    db = main.Database(db_path)
    first = creator_record("stable-key", "manualprofile")
    db.upsert_creator(first)
    db.close()

    from creator_repository import CreatorRepository
    repo = CreatorRepository(db_path)
    assert repo.update_creator("stable-key", {
        "country_code": "AE",
        "base_country": "United Arab Emirates",
        "country_confidence": "Manually verified by ShadeTools operator",
        "country_basis": "Official bio and management page",
        "country_sources": 2,
        "primary_contact_type": "Email",
        "primary_contact": "creator@example.com",
        "primary_contact_url": "https://creator.example/contact",
        "contact_verification": "Manually verified by ShadeTools operator",
        "contact_sources": 1,
        "contact_ready": True,
        "business_email": "creator@example.com",
        "email_verification": "Manually verified by ShadeTools operator",
        "email_sources": 1,
    })

    db = main.Database(db_path)
    automatic = creator_record("another-generated-key", "manualprofile")
    db.upsert_creator(automatic)
    rows = db.creator_rows()
    assert len(rows) == 1
    item = rows[0]
    assert item["base_country"] == "United Arab Emirates"
    assert item["primary_contact"] == "creator@example.com"
    assert item["business_email"] == "creator@example.com"
    assert item["country_confidence"].startswith("Manually verified")
    db.close()


def test_worker_command_contains_evidence_budget_and_discovery_tiktok(tmp_path: Path):
    store = AppStateStore(tmp_path / "state.db")
    worker = SearchWorker(store, base_dir=tmp_path)
    request = SearchRequest.create(
        target=50, countries="UAE", platforms="YouTube,TikTok", niches="Gaming",
        evidence_budget=95, tiktok_mode="discovery",
    )
    command = worker.build_command(request)
    assert command[command.index("--evidence-budget") + 1] == "95"
    assert command[command.index("--tiktok-mode") + 1] == "discovery"


def test_evidence_progress_stage_updates_job(tmp_path: Path):
    store = AppStateStore(tmp_path / "state.db")
    worker = SearchWorker(store, base_dir=tmp_path)
    store.create_job("job", {"target": 10}, str(tmp_path / "job.log"))
    store.update_job("job", status="running")
    worker._parse_progress("job", "[Evidence 3/10] Verifying country/contact: Creator Name")
    job = store.get_job("job")
    assert job["progress"] > 94
    assert "base country and contact" in job["message"]


def test_excel_export_contains_country_contact_and_review_sheets(tmp_path: Path):
    item = creator_record("export-key", "exportcreator")
    item.contact_evidence_json = json.dumps([{
        "contact_type": "Contact form", "value": "https://example.com/contact",
        "source_url": "https://example.com/contact", "source_type": "Official website contact page",
        "platform": "", "actionable": True, "business_signal": True,
    }])
    path = tmp_path / "report.xlsx"
    main.export_workbook(path, [item], [], [], [], [])
    workbook = load_workbook(path, read_only=True)
    assert "Contact Evidence" in workbook.sheetnames
    assert "Country Evidence" in workbook.sheetnames
    assert "Needs Review" in workbook.sheetnames
    workbook.close()


class FakeRepository:
    def __init__(self):
        self.creator = {
            "creator_key": "x", "tier": "Low", "identity_confidence": 90,
            "content_status": "Pass", "activity_status": "Active", "record_status": "Needs Review",
            "country_sources": 0, "contact_sources": 0, "email_sources": 0, "review_notes": "",
        }
        self.updates = {}

    def get_creator(self, key):
        return dict(self.creator)

    def update_creator(self, key, updates):
        self.updates.update(updates)
        self.creator.update(updates)
        return True


def test_manual_email_verification_updates_business_email_fields():
    api = DesktopAPI.__new__(DesktopAPI)
    api._repository = FakeRepository()
    result = api.verify_creator("x", {
        "country": "UAE",
        "country_basis": "Official profile and management page",
        "contact_type": "Email",
        "contact": "Business@Example.com",
        "contact_url": "https://example.com/contact",
    })
    assert result["ok"]
    assert api._repository.updates["business_email"] == "business@example.com"
    assert api._repository.updates["email_verification"].startswith("Manually verified")
    assert api._repository.updates["record_status"] == "Outreach Ready"


def test_manual_contact_form_rejects_non_url():
    api = DesktopAPI.__new__(DesktopAPI)
    api._repository = FakeRepository()
    result = api.verify_creator("x", {
        "contact_type": "Contact form",
        "contact": "not a link",
    })
    assert result["ok"] is False
    assert "valid public URL" in result["error"]


def test_ytdlp_cookie_failure_retries_without_browser_cookies(monkeypatch):
    calls = []

    class FakeYDL:
        def __init__(self, options):
            self.options = dict(options)
            calls.append(self.options)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def extract_info(self, url, download=False):
            if "cookiesfrombrowser" in self.options:
                raise RuntimeError("Could not copy Chrome cookie database")
            return {
                "channel_id": "creator-id",
                "uploader_id": "creator",
                "channel": "Creator Name",
                "description": "Public creator profile",
                "channel_follower_count": 200000,
                "entries": [],
            }

    monkeypatch.setenv("BROWSER_COOKIES", "chrome")
    monkeypatch.setattr(main.yt_dlp, "YoutubeDL", FakeYDL)
    candidate = main.Candidate(
        platform="Twitch", username="creator", url="https://www.twitch.tv/creator"
    )
    record = main.YtDlpInspector("Twitch").inspect(candidate)
    assert record.inspection_status == "OK"
    assert record.followers == 200000
    assert len(calls) == 2
    assert "cookiesfrombrowser" in calls[0]
    assert "cookiesfrombrowser" not in calls[1]
    assert "retry succeeded without cookies" in record.inspection_notes
