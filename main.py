from __future__ import annotations

import argparse
import csv
import hashlib
import ipaddress
import itertools
import json
import math
import os
import re
import socket
import sqlite3
import statistics
import time
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import parse_qs, urljoin, urlparse

import cv2
import dns.resolver
import instaloader
import numpy as np
import pandas as pd
import requests
import yt_dlp
from bs4 import BeautifulSoup
from ddgs import DDGS
from dotenv import load_dotenv
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from rapidfuzz import fuzz

from country_utils import resolve_countries, runtime_country_registry
from search_request import normalize_niches, normalize_platforms

from config import (
    ACTIVITY_WINDOWS,
    APPROVED_COUNTRIES,
    BUSINESS_TERMS,
    LOW_SHARE,
    LOW_TIER_MAX,
    MAX_LINKED_WEBSITES,
    MAX_THUMBNAILS_FOR_FACE_CHECK,
    MID_TIER_MAX,
    MIN_FOLLOWERS,
    NICHE_RULES,
    RECENT_POST_LIMIT,
    REQUEST_DELAY_SECONDS,
    SUSPICIOUS_CONTENT_TERMS,
    WEB_DISCOVERY_PLATFORMS,
    WEB_DISCOVERY_TERMS,
    WEBSITE_TIMEOUT_SECONDS,
    YOUTUBE_SEARCH_JOBS,
)

APP_VERSION = "6.2.0"
EMAIL_RE = re.compile(r"(?<![\w.+-])([A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,})(?![\w.-])", re.I)
URL_RE = re.compile(r"https?://[^\s<>\]\[()\"']+", re.I)
ARABIC_RE = re.compile(r"[\u0600-\u06FF]")
PHONE_RE = re.compile(r"(?<!\d)(?:\+?\d[\d\s().-]{6,}\d)(?!\d)")
WHATSAPP_HOSTS = {"wa.me", "api.whatsapp.com", "whatsapp.com", "www.whatsapp.com"}
TELEGRAM_HOSTS = {"t.me", "telegram.me", "www.t.me"}
CONTACT_FORM_HOSTS = {"forms.gle", "docs.google.com", "typeform.com", "form.typeform.com", "jotform.com", "form.jotform.com", "calendly.com"}
LINK_HUB_HOSTS = {"linktr.ee", "beacons.ai", "bio.site", "solo.to", "taplink.cc", "msha.ke", "lnk.bio"}

SOCIAL_DOMAINS = {
    "YouTube": ("youtube.com", "youtu.be"),
    "Instagram": ("instagram.com",),
    "TikTok": ("tiktok.com",),
    "Twitch": ("twitch.tv",),
    "X": ("x.com", "twitter.com"),
    "Facebook": ("facebook.com", "fb.com"),
}

BLOCKED_FETCH_HOSTS = {
    "youtube.com", "www.youtube.com", "youtu.be",
    "instagram.com", "www.instagram.com",
    "tiktok.com", "www.tiktok.com",
    "twitch.tv", "www.twitch.tv",
    "x.com", "www.x.com", "twitter.com", "www.twitter.com",
    "facebook.com", "www.facebook.com", "fb.com",
}

BAD_PROFILE_PATHS = {
    "Instagram": {"p", "reel", "reels", "stories", "explore", "accounts", "direct", "tv"},
    "TikTok": {"video", "tag", "music", "discover", "search", "login"},
    "Twitch": {"directory", "downloads", "jobs", "p", "settings", "subscriptions", "videos"},
}


@dataclass
class Candidate:
    platform: str
    url: str
    username: str = ""
    platform_id: str = ""
    display_name: str = ""
    expected_country: str = ""
    expected_countries: list[str] = field(default_factory=list)
    discovery_source: str = ""
    discovery_text: str = ""
    manual_followers: int | None = None


@dataclass
class Evidence:
    value: str
    source_url: str
    source_type: str
    platform: str = ""


@dataclass
class ContactEvidence:
    contact_type: str
    value: str
    source_url: str
    source_type: str
    platform: str = ""
    actionable: bool = True
    business_signal: bool = False


@dataclass
class ProfileRecord:
    platform: str
    username: str
    url: str
    platform_id: str = ""
    display_name: str = ""
    full_name: str = ""
    bio: str = ""
    followers: int | None = None
    followers_source: str = ""
    is_verified: bool = False
    last_post_at: str = ""
    posts_30: int = 0
    posts_90: int = 0
    activity_status: str = "Unknown"
    average_views: int | None = None
    recent_posts_checked: int = 0
    short_form_ratio: float | None = None
    human_presence_score: int = 0
    content_status: str = "Needs Review"
    content_notes: str = ""
    niche: str = "General creator — manual niche review required"
    language: str = "Unknown"
    availability_public: str = "Unknown"
    country_evidence: list[Evidence] = field(default_factory=list)
    email_evidence: list[Evidence] = field(default_factory=list)
    contact_evidence: list[ContactEvidence] = field(default_factory=list)
    linked_urls: list[str] = field(default_factory=list)
    website_urls: list[str] = field(default_factory=list)
    titles: list[str] = field(default_factory=list)
    descriptions: list[str] = field(default_factory=list)
    thumbnail_urls: list[str] = field(default_factory=list)
    discovery_text: str = ""
    expected_country: str = ""
    expected_countries: list[str] = field(default_factory=list)
    inspection_status: str = "OK"
    inspection_notes: str = ""
    checked_at: str = ""


@dataclass
class CreatorRecord:
    creator_key: str
    creator_name: str
    country_code: str
    base_country: str
    origin_country: str
    country_confidence: str
    country_sources: int
    primary_platform: str
    primary_followers: int | None
    tier: str
    niche: str
    language: str
    identity_confidence: int
    content_status: str
    human_presence_score: int
    activity_status: str
    last_post_at: str
    business_email: str
    email_verification: str
    email_sources: int
    availability_public: str
    availability_confirmed: str
    collaboration_status: str
    lead_score: int
    record_status: str
    review_notes: str
    youtube_url: str = ""
    instagram_url: str = ""
    tiktok_url: str = ""
    twitch_url: str = ""
    website_url: str = ""
    youtube_followers: int | None = None
    instagram_followers: int | None = None
    tiktok_followers: int | None = None
    twitch_followers: int | None = None
    checked_at: str = ""
    profiles_json: str = ""
    country_evidence_json: str = ""
    email_evidence_json: str = ""
    # v6 contact/country audit fields. Defaults preserve compatibility with older databases.
    primary_contact_type: str = ""
    primary_contact: str = ""
    primary_contact_url: str = ""
    contact_verification: str = "Not found"
    contact_sources: int = 0
    contact_ready: bool = False
    country_basis: str = "No verified base-country evidence"
    contact_evidence_json: str = "[]"
    search_market: str = ""


# ----------------------------- Utility functions -----------------------------

def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean_text(value: Any) -> str:
    return str(value or "").strip()


def normalize_email(value: str) -> str:
    return clean_text(value).lower().rstrip(".,;:)>")


def extract_emails(text: str) -> set[str]:
    return {normalize_email(match) for match in EMAIL_RE.findall(text or "")}


def extract_urls(text: str) -> list[str]:
    result: list[str] = []
    for raw in URL_RE.findall(text or ""):
        url = raw.rstrip(".,;:!?)،]")
        if url not in result:
            result.append(url)
    return result


def normalize_phone(value: str) -> str:
    raw = clean_text(value)
    if not raw:
        return ""
    leading_plus = raw.startswith("+")
    digits = re.sub(r"\D", "", raw)
    if len(digits) < 8 or len(digits) > 15:
        return ""
    return ("+" if leading_plus else "") + digits


def extract_phones(text: str) -> set[str]:
    phones: set[str] = set()
    for match in PHONE_RE.findall(text or ""):
        normalized = normalize_phone(match)
        if normalized:
            phones.add(normalized)
    return phones


def contact_evidence_from_text_and_links(
    text: str,
    urls: list[str],
    source_url: str,
    source_type: str,
    platform: str = "",
) -> list[ContactEvidence]:
    evidence: list[ContactEvidence] = []
    lowered = (text or "").lower()
    has_business_signal = any(term.lower() in lowered for term in BUSINESS_TERMS)
    for email in sorted(extract_emails(text)):
        evidence.append(ContactEvidence(
            contact_type="Email",
            value=email,
            source_url=source_url,
            source_type=source_type,
            platform=platform,
            actionable=True,
            business_signal=has_business_signal,
        ))
    for phone in sorted(extract_phones(text)):
        evidence.append(ContactEvidence(
            contact_type="Phone",
            value=phone,
            source_url=source_url,
            source_type=source_type,
            platform=platform,
            actionable=True,
            business_signal=has_business_signal,
        ))
    for raw_url in unique_urls(urls):
        parsed = urlparse(raw_url)
        host = normalized_host(raw_url)
        path = parsed.path.strip("/")
        query = parse_qs(parsed.query)
        if host in WHATSAPP_HOSTS or host.endswith(".whatsapp.com"):
            phone = normalize_phone(path or (query.get("phone") or [""])[0])
            evidence.append(ContactEvidence(
                contact_type="WhatsApp",
                value=phone or raw_url,
                source_url=source_url,
                source_type=source_type,
                platform=platform,
                actionable=True,
                business_signal=True,
            ))
        elif host in TELEGRAM_HOSTS or host.endswith(".t.me"):
            evidence.append(ContactEvidence(
                contact_type="Telegram",
                value=("@" + path.split("/")[0]) if path else raw_url,
                source_url=source_url,
                source_type=source_type,
                platform=platform,
                actionable=True,
                business_signal=has_business_signal,
            ))
        elif host in CONTACT_FORM_HOSTS or any(token in (parsed.path or "").lower() for token in ("contact", "booking", "inquiry", "enquiry", "business")):
            evidence.append(ContactEvidence(
                contact_type="Contact form",
                value=raw_url,
                source_url=source_url,
                source_type=source_type,
                platform=platform,
                actionable=True,
                business_signal=True,
            ))
        elif host in LINK_HUB_HOSTS:
            evidence.append(ContactEvidence(
                contact_type="Link hub",
                value=raw_url,
                source_url=source_url,
                source_type=source_type,
                platform=platform,
                actionable=True,
                business_signal=has_business_signal,
            ))
    return evidence


def dedupe_contacts(items: list[ContactEvidence]) -> list[ContactEvidence]:
    result: list[ContactEvidence] = []
    seen: set[tuple[str, str, str]] = set()
    for item in items:
        key = (item.contact_type.casefold(), item.value.casefold(), item.source_url.casefold())
        if item.value and key not in seen:
            seen.add(key)
            result.append(item)
    return result


def dedupe_evidence(items: list[Evidence]) -> list[Evidence]:
    result: list[Evidence] = []
    seen: set[tuple[str, str, str, str]] = set()
    for item in items:
        key = (item.value, item.source_url, item.source_type, item.platform)
        if item.value and key not in seen:
            seen.add(key)
            result.append(item)
    return result


def social_contact_fallback(profile: "ProfileRecord") -> ContactEvidence | None:
    if not profile.url:
        return None
    label = {
        "Instagram": "Instagram DM",
        "TikTok": "TikTok DM",
        "Twitch": "Twitch profile",
        "YouTube": "YouTube business page",
    }.get(profile.platform, f"{profile.platform} profile")
    return ContactEvidence(
        contact_type=label,
        value=profile.url,
        source_url=profile.url,
        source_type=f"Official {profile.platform} profile",
        platform=profile.platform,
        actionable=profile.platform in {"Instagram", "TikTok", "Twitch"},
        business_signal=profile.availability_public.startswith(("Open", "Possibly")),
    )


def normalized_host(url: str) -> str:
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


def domain_matches(host: str, domains: tuple[str, ...]) -> bool:
    host = host.lower().removeprefix("www.")
    return any(host == domain or host.endswith("." + domain) for domain in domains)


def canonical_profile_url(platform: str, username: str, fallback: str = "") -> str:
    username = username.strip().lstrip("@").strip("/")
    if platform == "YouTube":
        return fallback or f"https://www.youtube.com/@{username}"
    if platform == "Instagram":
        return f"https://www.instagram.com/{username}/"
    if platform == "TikTok":
        return f"https://www.tiktok.com/@{username}"
    if platform == "Twitch":
        return f"https://www.twitch.tv/{username}"
    return fallback


def parse_social_url(url: str) -> tuple[str, str, str] | None:
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower().removeprefix("www.")
        path_parts = [part for part in parsed.path.split("/") if part]
        if not host or not path_parts:
            return None

        platform = ""
        for name, domains in SOCIAL_DOMAINS.items():
            if domain_matches(host, domains):
                platform = name
                break
        if platform not in {"YouTube", "Instagram", "TikTok", "Twitch"}:
            return None

        if platform == "YouTube":
            if path_parts[0] in {"watch", "shorts", "playlist", "results", "feed"}:
                return None
            if path_parts[0] in {"channel", "c", "user"} and len(path_parts) > 1:
                username = path_parts[1]
            else:
                username = path_parts[0].lstrip("@")
            return platform, username.lower(), url

        first = path_parts[0].lstrip("@")
        if first.lower() in BAD_PROFILE_PATHS.get(platform, set()):
            return None
        if platform == "TikTok" and not path_parts[0].startswith("@"):
            return None
        if not re.fullmatch(r"[A-Za-z0-9._-]{2,60}", first):
            return None
        return platform, first.lower(), canonical_profile_url(platform, first, url)
    except Exception:
        return None


def unique_urls(urls: Iterable[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for url in urls:
        cleaned = clean_text(url)
        if not cleaned:
            continue
        key = cleaned.rstrip("/").lower()
        if key not in seen:
            seen.add(key)
            result.append(cleaned)
    return result


def is_public_web_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            return False
        host = (parsed.hostname or "").lower()
        if not host or host in BLOCKED_FETCH_HOSTS or host == "localhost" or host.endswith(".local"):
            return False
        for address in socket.getaddrinfo(host, None):
            ip = ipaddress.ip_address(address[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False
        return True
    except (ValueError, OSError, socket.gaierror):
        return False


def fetch_html(url: str) -> tuple[str, str]:
    if not is_public_web_url(url):
        return "", ""
    try:
        response = requests.get(
            url,
            timeout=WEBSITE_TIMEOUT_SECONDS,
            headers={"User-Agent": "Mozilla/5.0 (compatible; ShadeToolsCreatorResearch/2.0; +https://shadetools.com)"},
            allow_redirects=True,
        )
        response.raise_for_status()
        if not is_public_web_url(response.url):
            return "", ""
        if "text/html" not in response.headers.get("Content-Type", "").lower():
            return "", response.url
        return response.text[:2_000_000], response.url
    except requests.RequestException:
        return "", ""


def mailbox_domain_has_mx(email: str) -> bool:
    try:
        domain = email.split("@", 1)[1]
        return bool(dns.resolver.resolve(domain, "MX", lifetime=5))
    except Exception:
        return False


def parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        dt = value
    else:
        text = clean_text(value)
        if not text:
            return None
        if text.isdigit() and len(text) == 8:
            try:
                dt = datetime.strptime(text, "%Y%m%d")
            except ValueError:
                return None
        else:
            try:
                dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            except ValueError:
                return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def activity_from_dates(dates: list[datetime]) -> tuple[str, str, int, int]:
    if not dates:
        return "Unknown", "", 0, 0
    last = max(dates)
    days = max(0, (datetime.now(timezone.utc) - last).days)
    if days <= ACTIVITY_WINDOWS["Highly active"]:
        status = "Highly active"
    elif days <= ACTIVITY_WINDOWS["Active"]:
        status = "Active"
    elif days <= ACTIVITY_WINDOWS["Semi-active"]:
        status = "Semi-active"
    else:
        status = "Inactive"
    posts_30 = sum((datetime.now(timezone.utc) - date).days <= 30 for date in dates)
    posts_90 = sum((datetime.now(timezone.utc) - date).days <= 90 for date in dates)
    return status, last.isoformat(timespec="seconds"), posts_30, posts_90


def tier_for_followers(followers: int | None) -> str:
    if followers is None:
        return "Unknown"
    if followers < MIN_FOLLOWERS:
        return "Below minimum"
    if followers <= LOW_TIER_MAX:
        return "Low"
    if followers <= MID_TIER_MAX:
        return "Mid"
    return "High"


def detect_language(text: str) -> str:
    arabic = len(ARABIC_RE.findall(text or ""))
    latin = len(re.findall(r"[A-Za-z]", text or ""))
    if arabic and latin:
        return "Arabic / mixed" if arabic >= latin * 0.2 else "English / mixed"
    if arabic:
        return "Arabic"
    if latin:
        return "English"
    return "Unknown"


def detect_niche(text: str) -> str:
    lowered = (text or "").lower()
    scored: list[tuple[int, str]] = []
    for niche, keywords in NICHE_RULES.items():
        score = sum(1 for keyword in keywords if keyword.lower() in lowered)
        scored.append((score, niche))
    score, niche = max(scored, key=lambda item: item[0])
    return niche if score > 0 else "General creator — manual niche review required"


def _country_signal_matches(lowered_text: str, signal: str) -> bool:
    normalized = clean_text(signal).lower()
    if not normalized:
        return False
    # Latin single words must match as full words so Oman does not match "woman".
    if re.fullmatch(r"[a-z0-9]+", normalized):
        return re.search(rf"(?<![a-z0-9]){re.escape(normalized)}(?![a-z0-9])", lowered_text) is not None
    return normalized in lowered_text


def country_evidence_from_text(text: str, source_url: str, source_type: str, platform: str = "") -> list[Evidence]:
    lowered = (text or "").lower()
    evidence: list[Evidence] = []
    for code, data in APPROVED_COUNTRIES.items():
        matched = sorted({signal for signal in data["signals"] if _country_signal_matches(lowered, str(signal))})
        if matched:
            evidence.append(Evidence(code, source_url, f"{source_type}: {', '.join(matched[:4])}", platform))
    return evidence


def business_availability(text: str, has_email: bool) -> str:
    lowered = (text or "").lower()
    signal = any(term.lower() in lowered for term in BUSINESS_TERMS)
    if signal and has_email:
        return "Open (public business inquiry signal)"
    if has_email:
        return "Possibly open (public business email)"
    if signal:
        return "Possibly open (public collaboration signal)"
    return "Unknown"


def title_repetition_score(titles: list[str]) -> float:
    cleaned = [re.sub(r"\W+", " ", title.lower()).strip() for title in titles if clean_text(title)]
    if len(cleaned) < 3:
        return 0.0
    pairs = list(itertools.combinations(cleaned[:10], 2))
    if not pairs:
        return 0.0
    return round(statistics.mean(fuzz.ratio(a, b) for a, b in pairs) / 100, 2)


def face_ratio_from_thumbnails(urls: list[str]) -> float:
    if not urls:
        return 0.0
    cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    detector = cv2.CascadeClassifier(cascade_path)
    checked = 0
    with_face = 0
    for url in unique_urls(urls)[:MAX_THUMBNAILS_FOR_FACE_CHECK]:
        try:
            response = requests.get(url, timeout=8, headers={"User-Agent": "Mozilla/5.0"})
            response.raise_for_status()
            image = cv2.imdecode(np.frombuffer(response.content, np.uint8), cv2.IMREAD_COLOR)
            if image is None:
                continue
            checked += 1
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            faces = detector.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=4, minSize=(35, 35))
            if len(faces) > 0:
                with_face += 1
        except Exception:
            continue
    return round(with_face / checked, 2) if checked else 0.0


def content_quality(
    platform: str,
    titles: list[str],
    descriptions: list[str],
    durations: list[int],
    linked_social_count: int,
    display_name: str,
    face_ratio: float,
) -> tuple[int, str, str, float | None]:
    text = " ".join(titles + descriptions).lower()
    suspicious = [term for term in SUSPICIOUS_CONTENT_TERMS if term in text]
    short_ratio = round(sum(duration <= 180 for duration in durations) / len(durations), 2) if durations else None
    repetition = title_repetition_score(titles)

    score = 0
    score += min(25, round(face_ratio * 25))
    score += min(25, linked_social_count * 12)
    if len(display_name.strip().split()) >= 2:
        score += 15
    if repetition < 0.55:
        score += 20
    elif repetition < 0.75:
        score += 10
    if short_ratio is None or short_ratio < 0.95 or platform != "YouTube":
        score += 20

    notes: list[str] = [f"face thumbnails {face_ratio:.0%}", f"title repetition {repetition:.0%}"]
    if suspicious:
        notes.append("suspicious terms: " + ", ".join(suspicious[:4]))
        score = max(0, score - 25)
    if platform == "YouTube" and short_ratio is not None and short_ratio >= 0.95:
        notes.append("recent YouTube uploads are short-form only")
        status = "Rejected"
    elif suspicious and score < 45:
        status = "Rejected"
    elif score >= 55 and not suspicious:
        status = "Pass"
    else:
        status = "Needs Review"
    return min(score, 100), status, "; ".join(notes), short_ratio


def safe_http_error(error: HttpError) -> str:
    status = getattr(getattr(error, "resp", None), "status", "unknown")
    reason = clean_text(getattr(error, "reason", "")) or "API request failed"
    return f"HTTP {status}: {reason}"


def stable_key(*parts: str) -> str:
    payload = "|".join(clean_text(part).lower() for part in parts)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def profile_record_from_dict(data: dict[str, Any]) -> ProfileRecord:
    payload = dict(data)
    payload["country_evidence"] = [
        item if isinstance(item, Evidence) else Evidence(**item)
        for item in payload.get("country_evidence", [])
    ]
    payload["email_evidence"] = [
        item if isinstance(item, Evidence) else Evidence(**item)
        for item in payload.get("email_evidence", [])
    ]
    payload["contact_evidence"] = [
        item if isinstance(item, ContactEvidence) else ContactEvidence(**item)
        for item in payload.get("contact_evidence", [])
    ]
    allowed = set(ProfileRecord.__dataclass_fields__)
    return ProfileRecord(**{key: value for key, value in payload.items() if key in allowed})


# ------------------------------- Database ------------------------------------

def creator_identity_fingerprints(creator: CreatorRecord) -> set[str]:
    """Stable profile-level fingerprints used to update an existing creator row.

    Raw management email is intentionally not used by itself because one agency
    address can represent multiple creators. Platform IDs and official profile
    handles are safe identity anchors.
    """
    fingerprints: set[str] = set()
    try:
        profiles = json.loads(creator.profiles_json or "[]")
    except (TypeError, json.JSONDecodeError):
        profiles = []
    for profile in profiles:
        platform = clean_text(profile.get("platform")).casefold()
        username = clean_text(profile.get("username")).casefold().lstrip("@")
        platform_id = clean_text(profile.get("platform_id")).casefold()
        if platform and platform_id:
            fingerprints.add(f"platform_id:{platform}:{platform_id}")
        if platform and username:
            fingerprints.add(f"profile:{platform}:{username}")
    for url in [creator.youtube_url, creator.instagram_url, creator.tiktok_url, creator.twitch_url]:
        if not url:
            continue
        parsed = parse_social_url(url)
        if parsed:
            fingerprints.add(f"profile:{parsed[0].casefold()}:{parsed[1].casefold()}")
    return fingerprints


class Database:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA busy_timeout=30000")
        self._create_schema()

    def _create_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS profiles (
                profile_key TEXT PRIMARY KEY,
                platform TEXT NOT NULL,
                username TEXT NOT NULL,
                url TEXT NOT NULL,
                display_name TEXT,
                followers INTEGER,
                activity_status TEXT,
                content_status TEXT,
                data_json TEXT NOT NULL,
                checked_at TEXT NOT NULL
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_profiles_platform_username
            ON profiles(platform, username);

            CREATE TABLE IF NOT EXISTS creators (
                creator_key TEXT PRIMARY KEY,
                creator_name TEXT NOT NULL,
                country_code TEXT,
                tier TEXT,
                primary_platform TEXT,
                primary_followers INTEGER,
                business_email TEXT,
                record_status TEXT,
                availability_confirmed TEXT DEFAULT 'Unknown',
                collaboration_status TEXT DEFAULT 'Not contacted',
                outreach_status TEXT DEFAULT 'Not contacted',
                assigned_to TEXT DEFAULT '',
                last_contact_date TEXT DEFAULT '',
                next_action TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                data_json TEXT NOT NULL,
                checked_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS runs (
                run_id INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at TEXT NOT NULL,
                completed_at TEXT,
                candidates INTEGER DEFAULT 0,
                profiles INTEGER DEFAULT 0,
                creators INTEGER DEFAULT 0,
                selected INTEGER DEFAULT 0,
                warnings_json TEXT DEFAULT '[]'
            );

            CREATE TABLE IF NOT EXISTS selections (
                run_id INTEGER NOT NULL,
                creator_key TEXT NOT NULL,
                selected_at TEXT NOT NULL,
                PRIMARY KEY(run_id, creator_key)
            );
            CREATE INDEX IF NOT EXISTS idx_selections_creator_key ON selections(creator_key);

            CREATE TABLE IF NOT EXISTS selected_fingerprints (
                fingerprint TEXT PRIMARY KEY,
                creator_key TEXT NOT NULL,
                selected_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_selected_fingerprints_creator ON selected_fingerprints(creator_key);

            CREATE TABLE IF NOT EXISTS creator_identity_fingerprints (
                fingerprint TEXT PRIMARY KEY,
                creator_key TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_creator_identity_owner
            ON creator_identity_fingerprints(creator_key);
            """
        )
        self.conn.commit()
        self._backfill_creator_identity_fingerprints()

    def _backfill_creator_identity_fingerprints(self) -> None:
        rows = self.conn.execute("SELECT creator_key, data_json FROM creators").fetchall()
        payload: list[tuple[str, str, str]] = []
        timestamp = now_iso()
        for row in rows:
            try:
                data = json.loads(row["data_json"] or "{}")
                allowed = set(CreatorRecord.__dataclass_fields__)
                creator = CreatorRecord(**{key: value for key, value in data.items() if key in allowed})
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
            for fingerprint in creator_identity_fingerprints(creator):
                payload.append((fingerprint, row["creator_key"], timestamp))
        if payload:
            self.conn.executemany(
                "INSERT OR IGNORE INTO creator_identity_fingerprints(fingerprint, creator_key, updated_at) VALUES(?,?,?)",
                payload,
            )
            self.conn.commit()

    def _resolve_existing_creator_key(self, creator: CreatorRecord) -> str:
        if self.conn.execute("SELECT 1 FROM creators WHERE creator_key=?", (creator.creator_key,)).fetchone():
            return creator.creator_key
        for fingerprint in creator_identity_fingerprints(creator):
            row = self.conn.execute(
                "SELECT creator_key FROM creator_identity_fingerprints WHERE fingerprint=?",
                (fingerprint,),
            ).fetchone()
            if row:
                return str(row["creator_key"])
        return creator.creator_key

    def start_run(self) -> int:
        cursor = self.conn.execute("INSERT INTO runs(started_at) VALUES (?)", (now_iso(),))
        self.conn.commit()
        return int(cursor.lastrowid)

    def finish_run(self, run_id: int, candidates: int, profiles: int, creators: int, selected: int, warnings: list[str]) -> None:
        self.conn.execute(
            """UPDATE runs SET completed_at=?, candidates=?, profiles=?, creators=?, selected=?, warnings_json=?
               WHERE run_id=?""",
            (now_iso(), candidates, profiles, creators, selected, json.dumps(warnings, ensure_ascii=False), run_id),
        )
        self.conn.commit()

    def get_cached_profile(self, platform: str, username: str, max_age_days: int = 14) -> ProfileRecord | None:
        row = self.conn.execute(
            "SELECT data_json, checked_at FROM profiles WHERE platform=? AND lower(username)=lower(?)",
            (platform, username),
        ).fetchone()
        if not row:
            return None
        checked = parse_datetime(row["checked_at"])
        if not checked:
            return None
        age_days = (datetime.now(timezone.utc) - checked).days
        try:
            profile = profile_record_from_dict(json.loads(row["data_json"]))
        except (TypeError, json.JSONDecodeError, ValueError):
            return None
        allowed_age = 1 if profile.inspection_status == "Error" else max_age_days
        if age_days > allowed_age:
            return None
        return profile

    def upsert_profile(self, profile: ProfileRecord) -> None:
        key = stable_key(profile.platform, profile.username)
        self.conn.execute(
            """
            INSERT INTO profiles(profile_key, platform, username, url, display_name, followers,
                                 activity_status, content_status, data_json, checked_at)
            VALUES(?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(profile_key) DO UPDATE SET
                url=excluded.url, display_name=excluded.display_name, followers=excluded.followers,
                activity_status=excluded.activity_status, content_status=excluded.content_status,
                data_json=excluded.data_json, checked_at=excluded.checked_at
            """,
            (
                key, profile.platform, profile.username, profile.url, profile.display_name,
                profile.followers, profile.activity_status, profile.content_status,
                json.dumps(asdict(profile), ensure_ascii=False), profile.checked_at,
            ),
        )
        self.conn.commit()

    def upsert_creator(self, creator: CreatorRecord) -> None:
        creator.creator_key = self._resolve_existing_creator_key(creator)
        existing = self.conn.execute(
            "SELECT * FROM creators WHERE creator_key=?",
            (creator.creator_key,),
        ).fetchone()
        preserved = {
            "availability_confirmed": creator.availability_confirmed,
            "collaboration_status": creator.collaboration_status,
            "outreach_status": "Not contacted",
            "assigned_to": "",
            "last_contact_date": "",
            "next_action": "",
            "notes": "",
        }
        existing_data: dict[str, Any] = {}
        if existing:
            preserved.update({key: existing[key] for key in preserved})
            try:
                existing_data = json.loads(existing["data_json"] or "{}")
            except json.JSONDecodeError:
                existing_data = {}

        # Preserve explicit operator verification across future automated runs.
        if str(existing_data.get("country_confidence") or "").startswith("Manually verified"):
            for field_name in ("country_code", "base_country", "country_confidence", "country_basis", "country_sources"):
                if field_name in existing_data:
                    setattr(creator, field_name, existing_data[field_name])
        if str(existing_data.get("contact_verification") or "").startswith("Manually verified"):
            for field_name in (
                "primary_contact_type", "primary_contact", "primary_contact_url",
                "contact_verification", "contact_sources", "contact_ready",
                "business_email", "email_verification", "email_sources",
            ):
                if field_name in existing_data:
                    setattr(creator, field_name, existing_data[field_name])

        creator.availability_confirmed = preserved["availability_confirmed"] or "Unknown"
        creator.collaboration_status = preserved["collaboration_status"] or "Not contacted"

        # Re-evaluate readiness after preserved manual evidence is applied. Hard
        # failures (below minimum/rejected content/inactive) can never be bypassed.
        if creator.record_status != "Rejected":
            strict_checks = (
                creator.tier in {"Low", "Mid", "High"}
                and creator.country_confidence.startswith(("Confirmed", "Manually verified"))
                and creator.identity_confidence >= 75
                and creator.content_status == "Pass"
                and creator.activity_status in {"Highly active", "Active", "Semi-active"}
                and bool(creator.contact_ready)
            )
            creator.record_status = "Outreach Ready" if strict_checks else "Needs Review"

        self.conn.execute(
            """
            INSERT INTO creators(
                creator_key, creator_name, country_code, tier, primary_platform, primary_followers,
                business_email, record_status, availability_confirmed, collaboration_status,
                outreach_status, assigned_to, last_contact_date, next_action, notes, data_json, checked_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(creator_key) DO UPDATE SET
                creator_name=excluded.creator_name, country_code=excluded.country_code, tier=excluded.tier,
                primary_platform=excluded.primary_platform, primary_followers=excluded.primary_followers,
                business_email=excluded.business_email, record_status=excluded.record_status,
                data_json=excluded.data_json, checked_at=excluded.checked_at
            """,
            (
                creator.creator_key, creator.creator_name, creator.country_code, creator.tier,
                creator.primary_platform, creator.primary_followers, creator.business_email,
                creator.record_status, creator.availability_confirmed, creator.collaboration_status,
                preserved["outreach_status"], preserved["assigned_to"], preserved["last_contact_date"],
                preserved["next_action"], preserved["notes"],
                json.dumps(asdict(creator), ensure_ascii=False), creator.checked_at,
            ),
        )
        timestamp = now_iso()
        self.conn.executemany(
            "INSERT OR REPLACE INTO creator_identity_fingerprints(fingerprint, creator_key, updated_at) VALUES(?,?,?)",
            [(fingerprint, creator.creator_key, timestamp) for fingerprint in creator_identity_fingerprints(creator)],
        )
        self.conn.commit()

    def previous_selected_fingerprints(self) -> set[str]:
        rows = self.conn.execute("SELECT fingerprint FROM selected_fingerprints").fetchall()
        return {str(row["fingerprint"]) for row in rows}

    def record_selections(self, run_id: int, creators: Iterable[CreatorRecord]) -> None:
        creators = list(creators)
        timestamp = now_iso()
        self.conn.executemany(
            "INSERT OR IGNORE INTO selections(run_id, creator_key, selected_at) VALUES(?,?,?)",
            [(run_id, creator.creator_key, timestamp) for creator in creators],
        )
        fingerprint_rows: list[tuple[str, str, str]] = []
        for creator in creators:
            for fingerprint in creator_fingerprints(creator):
                fingerprint_rows.append((fingerprint, creator.creator_key, timestamp))
        self.conn.executemany(
            "INSERT OR IGNORE INTO selected_fingerprints(fingerprint, creator_key, selected_at) VALUES(?,?,?)",
            fingerprint_rows,
        )
        self.conn.commit()

    def run_rows(self) -> list[dict[str, Any]]:
        return [dict(row) for row in self.conn.execute("SELECT * FROM runs ORDER BY run_id DESC").fetchall()]

    def creator_rows(self) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM creators ORDER BY checked_at DESC").fetchall()
        result: list[dict[str, Any]] = []
        for row in rows:
            data = json.loads(row["data_json"])
            for field_name in [
                "availability_confirmed", "collaboration_status", "outreach_status", "assigned_to",
                "last_contact_date", "next_action", "notes",
            ]:
                data[field_name] = row[field_name]
            result.append(data)
        return result

    def close(self) -> None:
        self.conn.close()


# ------------------------------- Discovery -----------------------------------

def build_youtube(api_key: str):
    return build("youtube", "v3", developerKey=api_key, cache_discovery=False)


def discover_youtube(youtube, results_per_query: int, warnings: list[str]) -> list[Candidate]:
    candidates: dict[tuple[str, str], Candidate] = {}
    for index, job in enumerate(YOUTUBE_SEARCH_JOBS, 1):
        print(f"YouTube search {index}/{len(YOUTUBE_SEARCH_JOBS)}: {job['query']}")
        remaining = results_per_query
        page_token = None
        while remaining > 0:
            try:
                response = youtube.search().list(
                    part="snippet",
                    q=job["query"],
                    type="channel",
                    maxResults=min(50, remaining),
                    pageToken=page_token,
                    regionCode=job["country"],
                    safeSearch="moderate",
                ).execute()
            except HttpError as error:
                warnings.append(f"YouTube discovery failed for '{job['query']}': {safe_http_error(error)}")
                break
            for item in response.get("items", []):
                channel_id = clean_text(item.get("snippet", {}).get("channelId") or item.get("id", {}).get("channelId"))
                if not channel_id:
                    continue
                title = clean_text(item.get("snippet", {}).get("channelTitle") or item.get("snippet", {}).get("title"))
                candidate = Candidate(
                    platform="YouTube",
                    platform_id=channel_id,
                    username=channel_id.lower(),
                    url=f"https://www.youtube.com/channel/{channel_id}",
                    display_name=title,
                    expected_country=job["country"],
                    expected_countries=[job["country"]],
                    discovery_source="YouTube Data API search",
                    discovery_text=f"{job['query']} {title}",
                )
                key = (candidate.platform, candidate.username)
                if key in candidates:
                    candidates[key].discovery_text += " | " + job["query"]
                else:
                    candidates[key] = candidate
            remaining -= len(response.get("items", []))
            page_token = response.get("nextPageToken")
            if not page_token or not response.get("items"):
                break
    return list(candidates.values())


def discover_web(results_per_query: int, warnings: list[str]) -> list[Candidate]:
    candidates: dict[tuple[str, str], Candidate] = {}
    try:
        ddgs = DDGS(timeout=12)
    except TypeError:
        ddgs = DDGS()

    jobs: list[tuple[str, str, str]] = []
    for country_code, country_data in APPROVED_COUNTRIES.items():
        country_term = country_data["search_names"][0]
        for platform, domain in WEB_DISCOVERY_PLATFORMS.items():
            for term in WEB_DISCOVERY_TERMS:
                jobs.append((country_code, platform, f'site:{domain} "{country_term}" "{term}"'))

    for index, (country_code, expected_platform, query) in enumerate(jobs, 1):
        print(f"Web search {index}/{len(jobs)}: {expected_platform} / {APPROVED_COUNTRIES[country_code]['name']}")
        try:
            results = list(ddgs.text(query, max_results=results_per_query))
        except Exception as error:
            warnings.append(f"Web discovery failed for {query}: {type(error).__name__}")
            continue
        for result in results:
            href = clean_text(result.get("href") or result.get("url"))
            parsed = parse_social_url(href)
            if not parsed:
                continue
            platform, username, canonical_url = parsed
            if platform != expected_platform:
                continue
            title = clean_text(result.get("title"))
            body = clean_text(result.get("body"))
            key = (platform, username)
            candidate = Candidate(
                platform=platform,
                username=username,
                url=canonical_url,
                display_name=title,
                expected_country=country_code,
                expected_countries=[country_code],
                discovery_source="Public web search",
                discovery_text=f"{query} | {title} | {body}",
            )
            if key in candidates:
                candidates[key].discovery_text += " | " + body
            else:
                candidates[key] = candidate
        time.sleep(0.15)
    return list(candidates.values())


def load_seed_candidates(path: Path, warnings: list[str]) -> list[Candidate]:
    if not path.exists():
        return []
    candidates: list[Candidate] = []
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                url = clean_text(row.get("url"))
                parsed = parse_social_url(url)
                if not parsed:
                    warnings.append(f"Seed URL skipped because it is not a supported profile: {url}")
                    continue
                platform, username, canonical_url = parsed
                manual_followers = None
                follower_text = clean_text(row.get("manual_followers"))
                if follower_text.isdigit():
                    manual_followers = int(follower_text)
                country = clean_text(row.get("country_code")).upper()
                if country and country not in APPROVED_COUNTRIES:
                    warnings.append(f"Seed skipped because country is not approved: {url}")
                    continue
                candidates.append(Candidate(
                    platform=platform,
                    username=username,
                    url=canonical_url,
                    display_name=clean_text(row.get("creator_name")),
                    expected_country=country,
                    expected_countries=[country] if country else [],
                    discovery_source="seeds.csv",
                    discovery_text=clean_text(row.get("notes")),
                    manual_followers=manual_followers,
                ))
    except Exception as error:
        warnings.append(f"Could not read seeds.csv: {type(error).__name__}: {error}")
    return candidates


def dedupe_candidates(candidates: list[Candidate]) -> list[Candidate]:
    merged: dict[tuple[str, str], Candidate] = {}
    for candidate in candidates:
        key = (candidate.platform, candidate.username.lower())
        if key not in merged:
            merged[key] = candidate
            continue
        current = merged[key]
        current.discovery_text = " | ".join(filter(None, [current.discovery_text, candidate.discovery_text]))
        current.expected_country = current.expected_country or candidate.expected_country
        merged_countries = list(current.expected_countries)
        for code in [current.expected_country, candidate.expected_country, *candidate.expected_countries]:
            if code and code not in merged_countries:
                merged_countries.append(code)
        current.expected_countries = merged_countries
        current.display_name = current.display_name or candidate.display_name
        current.manual_followers = current.manual_followers or candidate.manual_followers
    return list(merged.values())


# ------------------------------- Inspectors ----------------------------------

def website_evidence(
    urls: list[str],
) -> tuple[list[Evidence], list[Evidence], list[ContactEvidence], list[str], list[str]]:
    """Inspect creator-controlled websites and contact pages.

    Returns email evidence, country evidence, all actionable contact evidence,
    linked social URLs, and the pages that were successfully checked. A page is
    never treated as creator-controlled merely because it appeared in a search
    result; it must have been linked from an inspected creator profile.
    """
    email_evidence: list[Evidence] = []
    country_evidence: list[Evidence] = []
    contact_evidence: list[ContactEvidence] = []
    social_links: list[str] = []
    checked_pages: list[str] = []
    visited: set[str] = set()

    for original_url in unique_urls(urls)[:MAX_LINKED_WEBSITES]:
        if original_url in visited or not is_public_web_url(original_url):
            continue
        visited.add(original_url)
        html, final_url = fetch_html(original_url)
        if not html:
            continue
        page_url = final_url or original_url
        checked_pages.append(page_url)
        soup = BeautifulSoup(html, "html.parser")
        text = soup.get_text(" ", strip=True)
        page_links = [urljoin(page_url, anchor.get("href", "")) for anchor in soup.find_all("a", href=True)]

        page_contacts = contact_evidence_from_text_and_links(
            text + " " + html, page_links, page_url, "Official linked website"
        )
        contact_evidence.extend(page_contacts)
        for item in page_contacts:
            if item.contact_type == "Email":
                email_evidence.append(Evidence(item.value, item.source_url, item.source_type, item.platform))
        country_evidence.extend(country_evidence_from_text(text, page_url, "Official linked website"))
        for href in page_links:
            if parse_social_url(href):
                social_links.append(href)

        base_host = normalized_host(page_url)
        contact_pages: list[str] = []
        for anchor in soup.find_all("a", href=True):
            label = (anchor.get_text(" ", strip=True) + " " + anchor["href"]).lower()
            if not any(word in label for word in (
                "contact", "about", "business", "media", "press", "booking",
                "management", "inquiry", "enquiry", "تواصل", "اعلان", "إعلان"
            )):
                continue
            candidate = urljoin(page_url, anchor["href"])
            if normalized_host(candidate) == base_host and candidate not in visited:
                contact_pages.append(candidate)

        for contact_url in unique_urls(contact_pages)[:3]:
            visited.add(contact_url)
            contact_html, contact_final = fetch_html(contact_url)
            if not contact_html:
                continue
            resolved = contact_final or contact_url
            checked_pages.append(resolved)
            contact_soup = BeautifulSoup(contact_html, "html.parser")
            contact_text = contact_soup.get_text(" ", strip=True)
            contact_links = [urljoin(resolved, a.get("href", "")) for a in contact_soup.find_all("a", href=True)]
            page_contacts = contact_evidence_from_text_and_links(
                contact_text + " " + contact_html,
                contact_links,
                resolved,
                "Official website contact page",
            )
            contact_evidence.extend(page_contacts)
            for item in page_contacts:
                if item.contact_type == "Email":
                    email_evidence.append(Evidence(item.value, item.source_url, item.source_type, item.platform))
            country_evidence.extend(
                country_evidence_from_text(contact_text, resolved, "Official website contact page")
            )

    return (
        dedupe_evidence(email_evidence),
        dedupe_evidence(country_evidence),
        dedupe_contacts(contact_evidence),
        unique_urls(social_links),
        unique_urls(checked_pages),
    )


class YouTubeInspector:
    def __init__(self, youtube):
        self.youtube = youtube

    def inspect(self, candidate: Candidate) -> ProfileRecord:
        record = ProfileRecord(
            platform="YouTube", username=candidate.username, platform_id=candidate.platform_id,
            url=candidate.url, display_name=candidate.display_name, discovery_text=candidate.discovery_text,
            expected_country=candidate.expected_country,
            expected_countries=list(candidate.expected_countries or ([candidate.expected_country] if candidate.expected_country else [])),
            checked_at=now_iso(),
        )
        try:
            channel_id = candidate.platform_id
            if not channel_id and candidate.username:
                response = self.youtube.channels().list(part="id", forHandle=candidate.username.lstrip("@")).execute()
                items = response.get("items", [])
                channel_id = items[0]["id"] if items else ""
            if not channel_id:
                raise ValueError("YouTube channel ID could not be resolved")

            response = self.youtube.channels().list(
                part="snippet,statistics,contentDetails,brandingSettings",
                id=channel_id,
            ).execute()
            items = response.get("items", [])
            if not items:
                raise ValueError("YouTube channel not found")
            item = items[0]
            snippet = item.get("snippet", {})
            statistics_data = item.get("statistics", {})
            branding = item.get("brandingSettings", {}).get("channel", {})
            record.platform_id = channel_id
            record.username = clean_text(snippet.get("customUrl") or channel_id).lstrip("@").lower()
            record.display_name = clean_text(snippet.get("title")) or candidate.display_name
            record.full_name = record.display_name
            record.bio = clean_text(snippet.get("description"))
            if not statistics_data.get("hiddenSubscriberCount") and statistics_data.get("subscriberCount") is not None:
                record.followers = int(statistics_data["subscriberCount"])
                record.followers_source = "YouTube Data API"
            if candidate.manual_followers is not None and record.followers is None:
                record.followers = candidate.manual_followers
                record.followers_source = "Manual seed"
            official_country = clean_text(branding.get("country")).upper()
            if official_country in APPROVED_COUNTRIES:
                record.country_evidence.append(Evidence(official_country, record.url, "YouTube official country field", "YouTube"))

            description_urls = extract_urls(record.bio)
            record.linked_urls.extend([url for url in description_urls if parse_social_url(url)])
            record.website_urls.extend([url for url in description_urls if is_public_web_url(url)])
            for email in extract_emails(record.bio):
                record.email_evidence.append(Evidence(email, record.url, "YouTube channel description", "YouTube"))
            record.country_evidence.extend(country_evidence_from_text(record.bio, record.url, "YouTube channel description", "YouTube"))
            record.country_evidence.extend(country_evidence_from_text(candidate.discovery_text, candidate.url, "Discovery result", "YouTube"))

            playlist_id = item.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads", "")
            video_items: list[dict[str, Any]] = []
            if playlist_id:
                try:
                    playlist_response = self.youtube.playlistItems().list(
                        part="snippet,contentDetails", playlistId=playlist_id, maxResults=RECENT_POST_LIMIT
                    ).execute()
                    video_ids = [entry.get("contentDetails", {}).get("videoId") for entry in playlist_response.get("items", [])]
                    video_ids = [video_id for video_id in video_ids if video_id]
                    if video_ids:
                        videos_response = self.youtube.videos().list(
                            part="snippet,contentDetails,statistics", id=",".join(video_ids)
                        ).execute()
                        video_items = videos_response.get("items", [])
                except HttpError as error:
                    if getattr(getattr(error, "resp", None), "status", None) not in {403, 404}:
                        raise
                    record.inspection_notes = "Recent uploads playlist unavailable; creator kept for review"

            dates: list[datetime] = []
            durations: list[int] = []
            views: list[int] = []
            for video in video_items:
                video_snippet = video.get("snippet", {})
                title = clean_text(video_snippet.get("title"))
                description = clean_text(video_snippet.get("description"))
                record.titles.append(title)
                record.descriptions.append(description)
                date = parse_datetime(video_snippet.get("publishedAt"))
                if date:
                    dates.append(date)
                duration_text = clean_text(video.get("contentDetails", {}).get("duration"))
                if duration_text:
                    match = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", duration_text)
                    if match:
                        hours, minutes, seconds = [int(value or 0) for value in match.groups()]
                        durations.append(hours * 3600 + minutes * 60 + seconds)
                view_count = video.get("statistics", {}).get("viewCount")
                if view_count is not None:
                    views.append(int(view_count))
                thumbnail = video_snippet.get("thumbnails", {}).get("high", {}).get("url") or video_snippet.get("thumbnails", {}).get("medium", {}).get("url")
                if thumbnail:
                    record.thumbnail_urls.append(thumbnail)
                for email in extract_emails(description):
                    source_url = f"https://www.youtube.com/watch?v={video.get('id', '')}"
                    record.email_evidence.append(Evidence(email, source_url, "YouTube video description", "YouTube"))
                record.linked_urls.extend([url for url in extract_urls(description) if parse_social_url(url)])
                record.website_urls.extend([url for url in extract_urls(description) if is_public_web_url(url)])

            record.recent_posts_checked = len(video_items)
            record.activity_status, record.last_post_at, record.posts_30, record.posts_90 = activity_from_dates(dates)
            record.average_views = round(statistics.mean(views)) if views else None
            combined = " ".join([record.display_name, record.bio] + record.titles + record.descriptions)
            record.niche = detect_niche(combined)
            record.language = detect_language(combined)
            face_ratio = face_ratio_from_thumbnails(record.thumbnail_urls)
            linked_count = len({parse_social_url(url)[0] for url in record.linked_urls if parse_social_url(url)})
            record.human_presence_score, record.content_status, record.content_notes, record.short_form_ratio = content_quality(
                "YouTube", record.titles, record.descriptions, durations, linked_count, record.display_name, face_ratio
            )
            record.availability_public = business_availability(combined, bool(record.email_evidence))
        except HttpError as error:
            record.inspection_status = "Error"
            record.inspection_notes = safe_http_error(error)
        except Exception as error:
            record.inspection_status = "Error"
            record.inspection_notes = f"{type(error).__name__}: {error}"
        return record


class InstagramInspector:
    def __init__(self):
        self.loader = instaloader.Instaloader(
            download_pictures=False, download_videos=False, download_video_thumbnails=False,
            download_geotags=False, download_comments=False, save_metadata=False, compress_json=False,
            quiet=True,
        )
        session_user = clean_text(os.getenv("INSTAGRAM_SESSION_USERNAME"))
        if session_user:
            try:
                self.loader.load_session_from_file(session_user)
            except Exception:
                pass

    def inspect(self, candidate: Candidate) -> ProfileRecord:
        record = ProfileRecord(
            platform="Instagram", username=candidate.username, url=canonical_profile_url("Instagram", candidate.username),
            display_name=candidate.display_name, discovery_text=candidate.discovery_text,
            expected_country=candidate.expected_country,
            expected_countries=list(candidate.expected_countries or ([candidate.expected_country] if candidate.expected_country else [])),
            checked_at=now_iso(),
        )
        try:
            profile = instaloader.Profile.from_username(self.loader.context, candidate.username)
            record.platform_id = str(profile.userid)
            record.username = profile.username.lower()
            record.display_name = clean_text(profile.full_name) or profile.username
            record.full_name = clean_text(profile.full_name)
            record.bio = clean_text(profile.biography)
            record.followers = int(profile.followers)
            record.followers_source = "Public Instagram profile via Instaloader"
            record.is_verified = bool(getattr(profile, "is_verified", False))
            external_url = clean_text(getattr(profile, "external_url", ""))
            if external_url:
                if parse_social_url(external_url):
                    record.linked_urls.append(external_url)
                elif is_public_web_url(external_url):
                    record.website_urls.append(external_url)
            for email in extract_emails(record.bio):
                record.email_evidence.append(Evidence(email, record.url, "Instagram biography", "Instagram"))
            record.country_evidence.extend(country_evidence_from_text(record.bio, record.url, "Instagram biography", "Instagram"))
            record.country_evidence.extend(country_evidence_from_text(candidate.discovery_text, candidate.url, "Discovery result", "Instagram"))

            dates: list[datetime] = []
            views: list[int] = []
            durations: list[int] = []
            for post in itertools.islice(profile.get_posts(), RECENT_POST_LIMIT):
                caption = clean_text(post.caption)
                record.titles.append(caption[:140])
                record.descriptions.append(caption)
                date = post.date_utc.replace(tzinfo=timezone.utc)
                dates.append(date)
                record.thumbnail_urls.append(str(post.url))
                video_views = getattr(post, "video_view_count", None)
                if isinstance(video_views, int):
                    views.append(video_views)
                for email in extract_emails(caption):
                    record.email_evidence.append(Evidence(email, f"https://www.instagram.com/p/{post.shortcode}/", "Instagram post caption", "Instagram"))
                for url in extract_urls(caption):
                    if parse_social_url(url):
                        record.linked_urls.append(url)
                    elif is_public_web_url(url):
                        record.website_urls.append(url)

            record.recent_posts_checked = len(dates)
            record.activity_status, record.last_post_at, record.posts_30, record.posts_90 = activity_from_dates(dates)
            record.average_views = round(statistics.mean(views)) if views else None
            combined = " ".join([record.display_name, record.bio] + record.descriptions)
            record.niche = detect_niche(combined)
            record.language = detect_language(combined)
            face_ratio = face_ratio_from_thumbnails(record.thumbnail_urls)
            linked_count = len({parse_social_url(url)[0] for url in record.linked_urls if parse_social_url(url)})
            record.human_presence_score, record.content_status, record.content_notes, record.short_form_ratio = content_quality(
                "Instagram", record.titles, record.descriptions, durations, linked_count, record.display_name, face_ratio
            )
            record.availability_public = business_availability(combined, bool(record.email_evidence))
        except Exception as error:
            record.inspection_status = "Error"
            record.inspection_notes = f"{type(error).__name__}: {error}"
            if candidate.manual_followers is not None:
                record.followers = candidate.manual_followers
                record.followers_source = "Manual seed"
        return record


class QuietYtLogger:
    def debug(self, message: str) -> None:
        pass

    def warning(self, message: str) -> None:
        pass

    def error(self, message: str) -> None:
        # Do not print raw extractor URLs or cookie paths to the terminal.
        pass


class DiscoveryOnlyInspector:
    """Keep a discovered profile without slow or unstable platform inspection."""

    def __init__(self, platform: str):
        self.platform = platform

    def inspect(self, candidate: Candidate) -> ProfileRecord:
        record = ProfileRecord(
            platform=self.platform,
            username=candidate.username,
            url=candidate.url,
            platform_id=candidate.platform_id or candidate.username,
            display_name=candidate.display_name or candidate.username,
            discovery_text=candidate.discovery_text,
            expected_country=candidate.expected_country,
            expected_countries=list(candidate.expected_countries or ([candidate.expected_country] if candidate.expected_country else [])),
            inspection_status="Needs Review",
            inspection_notes=f"{self.platform} deep inspection disabled; username and public URL retained.",
            checked_at=now_iso(),
        )
        record.country_evidence.extend(
            country_evidence_from_text(candidate.discovery_text, candidate.url, "Discovery result", self.platform)
        )
        if candidate.manual_followers is not None:
            record.followers = candidate.manual_followers
            record.followers_source = "Manual seed"
        return record


class YtDlpInspector:
    def __init__(self, platform: str):
        self.platform = platform

    def inspect(self, candidate: Candidate) -> ProfileRecord:
        record = ProfileRecord(
            platform=self.platform, username=candidate.username, url=candidate.url,
            display_name=candidate.display_name, discovery_text=candidate.discovery_text,
            expected_country=candidate.expected_country,
            expected_countries=list(candidate.expected_countries or ([candidate.expected_country] if candidate.expected_country else [])),
            checked_at=now_iso(),
        )
        options: dict[str, Any] = {
            "quiet": True, "no_warnings": True, "skip_download": True, "ignoreerrors": True,
            "playlistend": RECENT_POST_LIMIT,
            "socket_timeout": 9 if self.platform == "TikTok" else 15,
            "retries": 0 if self.platform == "TikTok" else 1,
            "noprogress": True, "extract_flat": False, "logger": QuietYtLogger(),
        }
        browser = clean_text(os.getenv("BROWSER_COOKIES")).casefold()
        supported_browsers = {"chrome", "edge", "firefox", "brave", "chromium", "opera", "vivaldi"}
        if browser in supported_browsers:
            options["cookiesfrombrowser"] = (browser,)
        try:
            try:
                with yt_dlp.YoutubeDL(options) as ydl:
                    info = ydl.extract_info(candidate.url, download=False)
            except Exception as cookie_error:
                # Chromium can lock its live cookie database on Windows. Retry the
                # public request without browser cookies instead of failing the
                # creator or freezing the full run.
                if "cookiesfrombrowser" not in options:
                    raise
                options.pop("cookiesfrombrowser", None)
                with yt_dlp.YoutubeDL(options) as ydl:
                    info = ydl.extract_info(candidate.url, download=False)
                record.inspection_notes = (
                    f"Browser-cookie access failed ({type(cookie_error).__name__}); "
                    "public metadata retry succeeded without cookies."
                )
            if not info:
                raise ValueError("No public profile metadata returned")
            entries = [entry for entry in (info.get("entries") or []) if entry]
            record.platform_id = clean_text(info.get("channel_id") or info.get("uploader_id") or candidate.username)
            record.username = clean_text(info.get("uploader_id") or info.get("channel_id") or candidate.username).lstrip("@").lower()
            record.display_name = clean_text(info.get("channel") or info.get("uploader") or info.get("title") or candidate.display_name or candidate.username)
            record.full_name = record.display_name
            record.bio = clean_text(info.get("description"))

            follower_values: list[int] = []
            for value in [info.get("channel_follower_count"), info.get("follower_count")]:
                if isinstance(value, (int, float)):
                    follower_values.append(int(value))
            dates: list[datetime] = []
            views: list[int] = []
            durations: list[int] = []
            top_urls = extract_urls(record.bio)
            record.linked_urls.extend([url for url in top_urls if parse_social_url(url)])
            record.website_urls.extend([url for url in top_urls if is_public_web_url(url)])
            for email in extract_emails(record.bio):
                record.email_evidence.append(Evidence(email, record.url, f"{self.platform} profile biography", self.platform))
            record.country_evidence.extend(country_evidence_from_text(record.bio, record.url, f"{self.platform} profile biography", self.platform))
            record.country_evidence.extend(country_evidence_from_text(candidate.discovery_text, candidate.url, "Discovery result", self.platform))

            for entry in entries[:RECENT_POST_LIMIT]:
                title = clean_text(entry.get("title"))
                description = clean_text(entry.get("description"))
                record.titles.append(title)
                record.descriptions.append(description)
                for value in [entry.get("channel_follower_count"), entry.get("follower_count")]:
                    if isinstance(value, (int, float)):
                        follower_values.append(int(value))
                timestamp = entry.get("timestamp") or entry.get("release_timestamp")
                date = None
                if timestamp:
                    try:
                        date = datetime.fromtimestamp(float(timestamp), tz=timezone.utc)
                    except (ValueError, TypeError, OSError):
                        pass
                if not date:
                    date = parse_datetime(entry.get("upload_date"))
                if date:
                    dates.append(date)
                if isinstance(entry.get("view_count"), (int, float)):
                    views.append(int(entry["view_count"]))
                if isinstance(entry.get("duration"), (int, float)):
                    durations.append(int(entry["duration"]))
                thumbnail = clean_text(entry.get("thumbnail"))
                if thumbnail:
                    record.thumbnail_urls.append(thumbnail)
                post_url = clean_text(entry.get("webpage_url") or entry.get("original_url") or candidate.url)
                for email in extract_emails(description):
                    record.email_evidence.append(Evidence(email, post_url, f"{self.platform} post description", self.platform))
                for url in extract_urls(description):
                    if parse_social_url(url):
                        record.linked_urls.append(url)
                    elif is_public_web_url(url):
                        record.website_urls.append(url)

            if follower_values:
                record.followers = max(follower_values)
                record.followers_source = f"Public {self.platform} metadata via yt-dlp"
            elif candidate.manual_followers is not None:
                record.followers = candidate.manual_followers
                record.followers_source = "Manual seed"
            record.recent_posts_checked = len(entries[:RECENT_POST_LIMIT])
            record.activity_status, record.last_post_at, record.posts_30, record.posts_90 = activity_from_dates(dates)
            record.average_views = round(statistics.mean(views)) if views else None
            combined = " ".join([record.display_name, record.bio] + record.titles + record.descriptions)
            record.niche = detect_niche(combined)
            record.language = detect_language(combined)
            face_ratio = face_ratio_from_thumbnails(record.thumbnail_urls)
            linked_count = len({parse_social_url(url)[0] for url in record.linked_urls if parse_social_url(url)})
            record.human_presence_score, record.content_status, record.content_notes, record.short_form_ratio = content_quality(
                self.platform, record.titles, record.descriptions, durations, linked_count, record.display_name, face_ratio
            )
            record.availability_public = business_availability(combined, bool(record.email_evidence))
        except Exception as error:
            record.inspection_status = "Error"
            record.inspection_notes = f"{type(error).__name__}: {error}"
            if candidate.manual_followers is not None:
                record.followers = candidate.manual_followers
                record.followers_source = "Manual seed"
        return record


def enrich_profile_with_websites(profile: ProfileRecord) -> ProfileRecord:
    # Promote all already-discovered emails into the unified contact model.
    for evidence in profile.email_evidence:
        profile.contact_evidence.append(ContactEvidence(
            contact_type="Email",
            value=evidence.value,
            source_url=evidence.source_url,
            source_type=evidence.source_type,
            platform=evidence.platform,
            actionable=True,
            business_signal=profile.availability_public.startswith(("Open", "Possibly")),
        ))

    combined_text = " ".join([profile.bio] + profile.descriptions)
    profile.contact_evidence.extend(contact_evidence_from_text_and_links(
        combined_text,
        profile.linked_urls + profile.website_urls,
        profile.url,
        f"Official {profile.platform} profile and public posts",
        profile.platform,
    ))

    email_evidence, country_evidence, contacts, social_links, checked_pages = website_evidence(profile.website_urls)
    profile.email_evidence.extend(email_evidence)
    profile.country_evidence.extend(country_evidence)
    profile.contact_evidence.extend(contacts)
    profile.linked_urls.extend(social_links)
    profile.website_urls = unique_urls(profile.website_urls + checked_pages)
    profile.linked_urls = unique_urls(profile.linked_urls)

    # Social DM is retained as a fallback contact method, but it is ranked below
    # business email, WhatsApp, phone, and official contact forms.
    fallback = social_contact_fallback(profile)
    if fallback:
        profile.contact_evidence.append(fallback)

    profile.email_evidence = dedupe_evidence(profile.email_evidence)
    profile.country_evidence = dedupe_evidence(profile.country_evidence)
    profile.contact_evidence = dedupe_contacts(profile.contact_evidence)
    if any(item.business_signal for item in profile.contact_evidence):
        profile.availability_public = "Open (public business/contact signal)"
    elif profile.availability_public == "Unknown" and any(item.actionable for item in profile.contact_evidence):
        profile.availability_public = "Possibly open (public contact route)"
    return profile


# --------------------------- Identity and aggregation -------------------------

class UnionFind:
    def __init__(self, size: int):
        self.parent = list(range(size))

    def find(self, value: int) -> int:
        while self.parent[value] != value:
            self.parent[value] = self.parent[self.parent[value]]
            value = self.parent[value]
        return value

    def union(self, first: int, second: int) -> None:
        a, b = self.find(first), self.find(second)
        if a != b:
            self.parent[b] = a


def profile_identity_key(profile: ProfileRecord) -> tuple[str, str]:
    return profile.platform, profile.username.lower()


def source_group(source_url: str, platform: str, source_type: str) -> str:
    if platform:
        return f"platform:{platform.casefold()}"
    host = normalized_host(source_url)
    if host:
        return f"host:{host}"
    return f"type:{source_type.casefold()}"


def independent_source_count(evidence: list[Evidence], value: str) -> int:
    return len({
        source_group(item.source_url, item.platform, item.source_type)
        for item in evidence
        if item.value == value
    })


def independent_contact_source_count(evidence: list[ContactEvidence], contact_type: str, value: str) -> int:
    return len({
        source_group(item.source_url, item.platform, item.source_type)
        for item in evidence
        if item.contact_type == contact_type and item.value.casefold() == value.casefold()
    })


def country_evidence_weight(item: Evidence) -> int:
    source = item.source_type.casefold()
    if source.startswith("discovery result"):
        return 0
    if "youtube official country field" in source:
        return 4
    if "official website" in source or "official linked website" in source:
        return 3
    if "profile biography" in source or "channel description" in source or "instagram biography" in source:
        return 2
    if "management" in source or "agency" in source:
        return 2
    if "public evidence search" in source or "interview" in source or "media profile" in source:
        return 1
    if item.platform:
        return 1
    return 1


def cluster_profiles(profiles: list[ProfileRecord]) -> list[list[ProfileRecord]]:
    uf = UnionFind(len(profiles))
    index_by_profile = {profile_identity_key(profile): index for index, profile in enumerate(profiles)}

    # Direct cross-platform links are the strongest identity signal.
    for index, profile in enumerate(profiles):
        for url in profile.linked_urls:
            parsed = parse_social_url(url)
            if not parsed:
                continue
            platform, username, _ = parsed
            other_index = index_by_profile.get((platform, username.lower()))
            if other_index is not None:
                uf.union(index, other_index)

    # A shared management email or phone is not enough to prove two profiles are
    # the same creator. Contact matches only support a merge when names/usernames
    # are also strongly similar. This prevents agency rosters from collapsing into
    # a single creator record.
    contact_to_indices: dict[tuple[str, str], list[int]] = defaultdict(list)
    for index, profile in enumerate(profiles):
        for evidence in profile.contact_evidence:
            if evidence.contact_type in {"Email", "WhatsApp", "Phone"} and evidence.value:
                contact_to_indices[(evidence.contact_type, evidence.value.casefold())].append(index)
    for indices in contact_to_indices.values():
        for first, second in itertools.combinations(indices, 2):
            a, b = profiles[first], profiles[second]
            if a.platform == b.platform:
                continue
            name_score = fuzz.token_set_ratio(a.display_name or a.username, b.display_name or b.username)
            username_score = fuzz.ratio(a.username.replace("_", ""), b.username.replace("_", ""))
            if name_score >= 82 or username_score >= 88:
                uf.union(first, second)

    # Conservative name/username match. It must be cross-platform and have matching country context.
    for first in range(len(profiles)):
        for second in range(first + 1, len(profiles)):
            a, b = profiles[first], profiles[second]
            if a.platform == b.platform:
                continue
            name_score = fuzz.token_set_ratio(a.display_name, b.display_name)
            username_score = fuzz.ratio(a.username.replace("_", ""), b.username.replace("_", ""))
            country_a = {item.value for item in a.country_evidence if country_evidence_weight(item) > 0}
            country_b = {item.value for item in b.country_evidence if country_evidence_weight(item) > 0}
            country_matches = bool(country_a & country_b)
            if country_matches and ((name_score >= 93 and username_score >= 70) or username_score >= 94):
                uf.union(first, second)

    clusters: dict[int, list[ProfileRecord]] = defaultdict(list)
    for index, profile in enumerate(profiles):
        clusters[uf.find(index)].append(profile)
    return list(clusters.values())


def aggregate_country(cluster: list[ProfileRecord]) -> tuple[str, str, int, list[Evidence], str]:
    all_evidence = dedupe_evidence([evidence for profile in cluster for evidence in profile.country_evidence])
    ranked: list[tuple[int, int, int, str, list[Evidence]]] = []
    for code in APPROVED_COUNTRIES:
        items = [item for item in all_evidence if item.value == code and country_evidence_weight(item) > 0]
        groups: dict[str, int] = {}
        for item in items:
            group = source_group(item.source_url, item.platform, item.source_type)
            groups[group] = max(groups.get(group, 0), country_evidence_weight(item))
        independent = len(groups)
        score = sum(groups.values())
        authoritative = sum(weight >= 3 for weight in groups.values())
        ranked.append((score, independent, authoritative, code, items))

    if not ranked:
        return "", "Not verified", 0, all_evidence, "No usable country evidence was found."
    score, independent, authoritative, best_code, items = max(ranked, key=lambda row: (row[0], row[1], row[2]))
    ties = [row for row in ranked if row[:3] == (score, independent, authoritative) and score > 0]
    if score <= 0 or len(ties) > 1:
        return "", "Not verified", 0, all_evidence, "Country evidence was missing or conflicting."

    official_sources = [item for item in items if country_evidence_weight(item) >= 2]
    basis_parts = []
    for item in sorted(items, key=country_evidence_weight, reverse=True)[:4]:
        label = item.source_type.split(":", 1)[0]
        host = normalized_host(item.source_url) or item.platform or "public source"
        basis_parts.append(f"{label} ({host})")
    basis = "; ".join(dict.fromkeys(basis_parts))

    if independent >= 2 and score >= 4 and official_sources:
        return best_code, "Confirmed from independent public evidence", independent, all_evidence, basis
    if independent >= 1 and score >= 3:
        return best_code, "Strong single-source signal — second source required", independent, all_evidence, basis
    return best_code, "Weak country signal — manual verification required", independent, all_evidence, basis


def aggregate_email(cluster: list[ProfileRecord]) -> tuple[str, str, int, list[Evidence]]:
    all_evidence = dedupe_evidence([evidence for profile in cluster for evidence in profile.email_evidence])
    emails = sorted({evidence.value for evidence in all_evidence})
    if not emails:
        return "", "Not found", 0, all_evidence
    ranked = []
    for email in emails:
        count = independent_source_count(all_evidence, email)
        mx = mailbox_domain_has_mx(email)
        ranked.append((count, mx, email))
    count, has_mx, email = max(ranked, key=lambda item: (item[0], item[1]))
    if count >= 2 and has_mx:
        status = "Verified from 2+ independent public sources; domain has MX"
    elif count >= 2:
        status = "Matched on 2+ sources; mailbox domain needs review"
    elif has_mx:
        status = "Single official/public source; domain has MX"
    else:
        status = "Single public source; domain unverified"
    return email, status, count, all_evidence


def aggregate_contact(
    cluster: list[ProfileRecord],
    email: str,
    email_status: str,
    email_sources: int,
) -> tuple[str, str, str, str, int, bool, list[ContactEvidence]]:
    contacts = dedupe_contacts([item for profile in cluster for item in profile.contact_evidence])
    # Ensure legacy email evidence is included even when it predates the contact model.
    for profile in cluster:
        for item in profile.email_evidence:
            contacts.append(ContactEvidence(
                contact_type="Email", value=item.value, source_url=item.source_url,
                source_type=item.source_type, platform=item.platform, actionable=True,
                business_signal=profile.availability_public.startswith(("Open", "Possibly")),
            ))
    contacts = dedupe_contacts(contacts)

    candidates: list[tuple[int, int, ContactEvidence, str, bool]] = []
    for item in contacts:
        if not item.actionable or not item.value:
            continue
        count = independent_contact_source_count(contacts, item.contact_type, item.value)
        official = item.platform != "" or "official" in item.source_type.casefold()
        verification = "Public contact method"
        ready = False
        score = 0
        if item.contact_type == "Email":
            mx = mailbox_domain_has_mx(item.value)
            if count >= 2 and mx:
                score, ready = 100, True
                verification = "Email matched on 2+ independent official/public sources; domain has MX"
            elif count >= 2:
                score = 84
                verification = "Email matched on 2+ sources; domain needs review"
            elif mx and official:
                score = 74
                verification = "Email found on one official source; domain has MX"
            else:
                score = 55
                verification = "Email found on one public source"
        elif item.contact_type == "WhatsApp":
            if (count >= 2) or (official and item.business_signal):
                score, ready = 96, True
                verification = "Official business WhatsApp link"
            else:
                score = 72
                verification = "Public WhatsApp link; business ownership needs review"
        elif item.contact_type == "Phone":
            if (count >= 2) or (official and item.business_signal):
                score, ready = 92, True
                verification = "Official public business phone"
            else:
                score = 68
                verification = "Public phone; ownership needs review"
        elif item.contact_type == "Contact form":
            if official:
                score, ready = 90, True
                verification = "Official website contact/booking form"
            else:
                score = 62
                verification = "Public contact form; ownership needs review"
        elif item.contact_type == "Telegram":
            if official and item.business_signal:
                score, ready = 82, True
                verification = "Official public Telegram contact"
            else:
                score = 58
                verification = "Public Telegram profile"
        elif item.contact_type == "Link hub":
            score = 65 if official else 50
            verification = "Creator-linked public link hub"
        elif item.contact_type in {"Instagram DM", "TikTok DM", "Twitch profile"}:
            score = 48 if item.business_signal else 38
            verification = "Official social profile available for direct outreach"
        else:
            score = 40
        candidates.append((score, count, item, verification, ready))

    if not candidates:
        return "", "", "", "Not found", 0, False, contacts
    score, count, best, verification, ready = max(candidates, key=lambda row: (row[0], row[1]))
    contact_url = best.value if best.value.startswith(("http://", "https://")) else best.source_url
    return best.contact_type, best.value, contact_url, verification, count, ready, contacts


def identity_confidence(cluster: list[ProfileRecord]) -> int:
    if len(cluster) == 1:
        profile = cluster[0]
        score = 65
        if profile.inspection_status == "OK":
            score += 5
        if profile.email_evidence:
            score += 5
        if profile.human_presence_score >= 55:
            score += 10
        return min(score, 85)
    score = 55
    emails = Counter(e.value for p in cluster for e in p.email_evidence)
    if emails and max(emails.values()) >= 2:
        score += 25
    direct_links = 0
    identities = {profile_identity_key(profile) for profile in cluster}
    for profile in cluster:
        for url in profile.linked_urls:
            parsed = parse_social_url(url)
            if parsed and (parsed[0], parsed[1]) in identities:
                direct_links += 1
    if direct_links:
        score += 20
    names = [profile.display_name for profile in cluster if profile.display_name]
    if len(names) >= 2 and min(fuzz.token_set_ratio(a, b) for a, b in itertools.combinations(names, 2)) >= 85:
        score += 10
    return min(score, 100)


def overall_activity(primary: ProfileRecord) -> tuple[str, str]:
    return primary.activity_status, primary.last_post_at


def choose_primary(cluster: list[ProfileRecord]) -> ProfileRecord:
    return max(
        cluster,
        key=lambda profile: (
            profile.followers if profile.followers is not None else -1,
            profile.human_presence_score,
            profile.recent_posts_checked,
        ),
    )


def choose_niche(cluster: list[ProfileRecord], primary: ProfileRecord) -> str:
    meaningful = [profile.niche for profile in cluster if not profile.niche.startswith("General creator")]
    if primary.niche and not primary.niche.startswith("General creator"):
        return primary.niche
    return Counter(meaningful).most_common(1)[0][0] if meaningful else primary.niche


def creator_lead_score(
    country_sources: int,
    country_confidence: str,
    tier: str,
    contact_ready: bool,
    contact_sources: int,
    identity_score: int,
    content_status: str,
    human_score: int,
    activity: str,
    availability: str,
) -> int:
    score = 0
    if country_confidence.startswith("Confirmed"):
        score += 22
    elif country_sources >= 1:
        score += 8
    score += 15 if tier in {"Low", "Mid", "High"} else 0
    score += 21 if contact_ready else 10 if contact_sources >= 1 else 0
    score += min(14, round(identity_score * 0.14))
    score += 14 if content_status == "Pass" else 6 if content_status == "Needs Review" else 0
    score += min(5, round(human_score * 0.05))
    score += {"Highly active": 7, "Active": 6, "Semi-active": 3}.get(activity, 0)
    score += 2 if availability.startswith("Open") else 1 if availability.startswith("Possibly") else 0
    return min(score, 100)


def aggregate_creator(cluster: list[ProfileRecord], existing_manual: dict[str, str] | None = None) -> CreatorRecord:
    primary = choose_primary(cluster)
    followers = primary.followers
    tier = tier_for_followers(followers)
    country_code, country_confidence, country_sources, country_evidence, country_basis = aggregate_country(cluster)
    email, email_status, email_sources, email_evidence = aggregate_email(cluster)
    (
        primary_contact_type, primary_contact, primary_contact_url, contact_verification,
        contact_sources, contact_ready, contact_evidence,
    ) = aggregate_contact(cluster, email, email_status, email_sources)
    identity_score = identity_confidence(cluster)
    human_score = max((profile.human_presence_score for profile in cluster), default=0)
    content_status = "Pass" if primary.content_status == "Pass" and human_score >= 55 else primary.content_status
    activity, last_post = overall_activity(primary)
    availability_options = [profile.availability_public for profile in cluster]
    availability = "Open (public business inquiry signal)" if any(value.startswith("Open") for value in availability_options) else (
        "Possibly open (public signal)" if any(value.startswith("Possibly") for value in availability_options) else "Unknown"
    )
    profile_by_platform = {profile.platform: profile for profile in cluster}
    creator_name = primary.display_name or primary.username
    stable_identity = email or primary_contact or f"{primary.platform}:{primary.username}"
    creator_key = stable_key(stable_identity, country_code or "unverified")
    languages = [p.language for p in cluster if p.language and p.language != "Unknown"]
    language = primary.language if primary.language != "Unknown" else (Counter(languages).most_common(1)[0][0] if languages else "Unknown")
    niche = choose_niche(cluster, primary)

    search_codes = []
    for profile in cluster:
        for code in ([profile.expected_country] + list(profile.expected_countries)):
            if code and code not in search_codes:
                search_codes.append(code)
    search_market = ", ".join(APPROVED_COUNTRIES.get(code, {}).get("name", code) for code in search_codes)

    notes: list[str] = []
    record_status = "Needs Review"
    if tier == "Below minimum":
        record_status = "Rejected"
        notes.append("Largest verified platform is below 100K followers")
    elif tier == "Unknown":
        notes.append("No verified follower count on any platform")
    if not country_confidence.startswith("Confirmed"):
        notes.append("Base country is not confirmed by independent evidence")
    if identity_score < 75 and len(cluster) > 1:
        notes.append("Cross-platform identity match needs review")
    if content_status != "Pass":
        notes.append("Original human-led content needs review" if content_status == "Needs Review" else "Content failed originality rules")
        if content_status == "Rejected":
            record_status = "Rejected"
    if activity == "Inactive":
        notes.append("Primary platform is inactive for more than 60 days")
    elif activity == "Unknown":
        notes.append("Primary-platform activity could not be verified")
    if not contact_ready:
        if primary_contact:
            notes.append(f"{primary_contact_type} was found but still needs contact verification")
        else:
            notes.append("No actionable public contact method was verified")

    confirmed_availability = (existing_manual or {}).get("availability_confirmed", "Unknown")
    collaboration_status = (existing_manual or {}).get("collaboration_status", "Not contacted")
    lead_score = creator_lead_score(
        country_sources, country_confidence, tier, contact_ready, contact_sources, identity_score,
        content_status, human_score, activity, availability,
    )
    if (
        record_status != "Rejected"
        and tier in {"Low", "Mid", "High"}
        and country_confidence.startswith("Confirmed")
        and identity_score >= 75
        and content_status == "Pass"
        and activity in {"Highly active", "Active", "Semi-active"}
        and contact_ready
    ):
        record_status = "Outreach Ready"

    profiles_payload = [asdict(profile) for profile in cluster]
    base_country = APPROVED_COUNTRIES.get(country_code, {}).get("name", "") if country_code else ""
    return CreatorRecord(
        creator_key=creator_key,
        creator_name=creator_name,
        country_code=country_code,
        base_country=base_country,
        origin_country="Unknown / manual review",
        country_confidence=country_confidence,
        country_sources=country_sources,
        primary_platform=primary.platform,
        primary_followers=followers,
        tier=tier,
        niche=niche,
        language=language,
        identity_confidence=identity_score,
        content_status=content_status,
        human_presence_score=human_score,
        activity_status=activity,
        last_post_at=last_post,
        business_email=email,
        email_verification=email_status,
        email_sources=email_sources,
        availability_public=availability,
        availability_confirmed=confirmed_availability,
        collaboration_status=collaboration_status,
        lead_score=lead_score,
        record_status=record_status,
        review_notes="; ".join(dict.fromkeys(notes)),
        youtube_url=profile_by_platform.get("YouTube", ProfileRecord("", "", "")).url if "YouTube" in profile_by_platform else "",
        instagram_url=profile_by_platform.get("Instagram", ProfileRecord("", "", "")).url if "Instagram" in profile_by_platform else "",
        tiktok_url=profile_by_platform.get("TikTok", ProfileRecord("", "", "")).url if "TikTok" in profile_by_platform else "",
        twitch_url=profile_by_platform.get("Twitch", ProfileRecord("", "", "")).url if "Twitch" in profile_by_platform else "",
        website_url=next((url for profile in cluster for url in profile.website_urls), ""),
        youtube_followers=profile_by_platform.get("YouTube").followers if "YouTube" in profile_by_platform else None,
        instagram_followers=profile_by_platform.get("Instagram").followers if "Instagram" in profile_by_platform else None,
        tiktok_followers=profile_by_platform.get("TikTok").followers if "TikTok" in profile_by_platform else None,
        twitch_followers=profile_by_platform.get("Twitch").followers if "Twitch" in profile_by_platform else None,
        checked_at=now_iso(),
        profiles_json=json.dumps(profiles_payload, ensure_ascii=False),
        country_evidence_json=json.dumps([asdict(evidence) for evidence in country_evidence], ensure_ascii=False),
        email_evidence_json=json.dumps([asdict(evidence) for evidence in email_evidence], ensure_ascii=False),
        primary_contact_type=primary_contact_type,
        primary_contact=primary_contact,
        primary_contact_url=primary_contact_url,
        contact_verification=contact_verification,
        contact_sources=contact_sources,
        contact_ready=contact_ready,
        country_basis=country_basis or "No verified base-country evidence",
        contact_evidence_json=json.dumps([asdict(item) for item in contact_evidence], ensure_ascii=False),
        search_market=search_market,
    )


def cluster_needs_evidence(cluster: list[ProfileRecord]) -> bool:
    country_code, confidence, _, _, _ = aggregate_country(cluster)
    email, email_status, email_sources, _ = aggregate_email(cluster)
    _, contact, _, _, _, contact_ready, _ = aggregate_contact(cluster, email, email_status, email_sources)
    return (not confidence.startswith("Confirmed")) or (not contact_ready) or (not contact)


def enrich_cluster_with_public_evidence(
    cluster: list[ProfileRecord],
    country_specs: list[Any],
    warnings: list[str],
    max_results: int = 5,
) -> None:
    """Run one focused public-evidence search for an otherwise promising creator.

    Search snippets are only supporting evidence. Contact details become actionable
    only when the result is an exact inspected social profile, a creator-linked
    website, or a plausible management/contact page that can be fetched.
    """
    if not cluster or not cluster_needs_evidence(cluster):
        return
    primary = choose_primary(cluster)
    identity = clean_text(primary.display_name or primary.username)
    if not identity:
        return
    target_names = [spec.name for spec in country_specs]
    expected_codes = {code for profile in cluster for code in ([profile.expected_country] + list(profile.expected_countries)) if code}
    preferred_names = [APPROVED_COUNTRIES.get(code, {}).get("name", code) for code in expected_codes]
    country_terms = preferred_names or target_names
    query = f'"{identity}" {" OR ".join(country_terms[:3])} contact business management'
    try:
        try:
            ddgs = DDGS(timeout=10)
        except TypeError:
            ddgs = DDGS()
        results = list(ddgs.text(query, max_results=max_results))
    except Exception as error:
        warnings.append(f"Evidence search failed for {identity}: {type(error).__name__}")
        return

    official_hosts = {normalized_host(url) for profile in cluster for url in profile.website_urls if normalized_host(url)}
    exact_social_urls = {canonical_profile_url(profile.platform, profile.username, profile.url).rstrip("/") for profile in cluster}
    sink = primary
    for result in results:
        href = clean_text(result.get("href") or result.get("url"))
        title = clean_text(result.get("title"))
        body = clean_text(result.get("body"))
        if not href:
            continue
        snippet = f"{title} {body}"
        sink.country_evidence.extend(
            country_evidence_from_text(snippet, href, "Public evidence search result")
        )

        host = normalized_host(href)
        canonical = href.rstrip("/")
        title_match = fuzz.token_set_ratio(identity, title) >= 70
        management_hint = any(term in (title + " " + href).casefold() for term in (
            "management", "manager", "agency", "talent", "contact", "booking", "business"
        ))
        trusted_result = host in official_hosts or canonical in exact_social_urls
        fetch_candidate = is_public_web_url(href) and (trusted_result or (title_match and management_hint))

        if trusted_result:
            sink.contact_evidence.extend(contact_evidence_from_text_and_links(
                snippet, [href], href, "Public evidence search on official creator source", primary.platform
            ))
        if not fetch_candidate:
            continue
        html, final_url = fetch_html(href)
        if not html:
            continue
        page_url = final_url or href
        soup = BeautifulSoup(html, "html.parser")
        page_text = soup.get_text(" ", strip=True)
        page_links = [urljoin(page_url, a.get("href", "")) for a in soup.find_all("a", href=True)]
        source_label = "Official creator website evidence" if normalized_host(page_url) in official_hosts else "Public management/contact page"
        sink.country_evidence.extend(country_evidence_from_text(page_text, page_url, source_label))
        found_contacts = contact_evidence_from_text_and_links(
            page_text + " " + html, page_links, page_url, source_label
        )
        sink.contact_evidence.extend(found_contacts)
        for item in found_contacts:
            if item.contact_type == "Email":
                sink.email_evidence.append(Evidence(item.value, item.source_url, item.source_type, item.platform))

    sink.country_evidence = dedupe_evidence(sink.country_evidence)
    sink.email_evidence = dedupe_evidence(sink.email_evidence)
    sink.contact_evidence = dedupe_contacts(sink.contact_evidence)


def enrich_promising_clusters(
    clusters: list[list[ProfileRecord]],
    country_specs: list[Any],
    warnings: list[str],
    budget: int,
) -> None:
    promising = [
        cluster for cluster in clusters
        if cluster and choose_primary(cluster).followers is not None
        and choose_primary(cluster).followers >= MIN_FOLLOWERS
        and choose_primary(cluster).content_status != "Rejected"
        and choose_primary(cluster).activity_status != "Inactive"
        and cluster_needs_evidence(cluster)
    ]
    promising.sort(key=lambda cluster: choose_primary(cluster).followers or 0, reverse=True)
    for index, cluster in enumerate(promising[:max(0, budget)], 1):
        primary = choose_primary(cluster)
        print(f"[Evidence {index}/{min(len(promising), max(0, budget))}] Verifying country/contact: {primary.display_name or primary.username}")
        enrich_cluster_with_public_evidence(cluster, country_specs, warnings)
        time.sleep(0.15)


def discover_linked_candidates(profiles: list[ProfileRecord]) -> list[Candidate]:
    candidates: list[Candidate] = []
    for profile in profiles:
        for url in profile.linked_urls:
            parsed = parse_social_url(url)
            if not parsed:
                continue
            platform, username, canonical = parsed
            candidates.append(Candidate(
                platform=platform, username=username, url=canonical,
                expected_country=profile.expected_country,
                expected_countries=list(profile.expected_countries or ([profile.expected_country] if profile.expected_country else [])),
                discovery_source=f"Linked from {profile.platform}",
                discovery_text=f"Linked by {profile.url}",
            ))
    return dedupe_candidates(candidates)


# ------------------------------- Selection -----------------------------------

def creator_fingerprints(creator: CreatorRecord) -> set[str]:
    fingerprints = {f"creator:{creator.creator_key}"}
    # Never use a management/agency email as a standalone duplicate key. Multiple
    # legitimate creators can share one roster inbox. Pair it with the normalized
    # creator name as a fallback while profile IDs/handles remain the strongest keys.
    if creator.business_email and creator.creator_name:
        normalized_name = re.sub(r"[^a-z0-9]+", "", creator.creator_name.casefold())
        if normalized_name:
            fingerprints.add(
                f"contact_identity:{normalized_name}:{normalize_email(creator.business_email)}"
            )
    for platform, url in [
        ("YouTube", creator.youtube_url),
        ("Instagram", creator.instagram_url),
        ("TikTok", creator.tiktok_url),
        ("Twitch", creator.twitch_url),
    ]:
        if url:
            parsed = parse_social_url(url)
            if parsed:
                fingerprints.add(f"profile:{parsed[0].casefold()}:{parsed[1].casefold()}")
            else:
                fingerprints.add(f"url:{url.casefold().rstrip('/')}")
    try:
        profiles = json.loads(creator.profiles_json or "[]")
    except (TypeError, json.JSONDecodeError):
        profiles = []
    for profile in profiles:
        platform = clean_text(profile.get("platform")).casefold()
        username = clean_text(profile.get("username")).casefold().lstrip("@")
        platform_id = clean_text(profile.get("platform_id")).casefold()
        if platform and username:
            fingerprints.add(f"profile:{platform}:{username}")
        if platform and platform_id:
            fingerprints.add(f"platform_id:{platform}:{platform_id}")
    return fingerprints

def select_exact_batch(
    creators: list[CreatorRecord],
    target: int,
    excluded_fingerprints: set[str] | None = None,
) -> tuple[list[CreatorRecord], list[str]]:
    warnings: list[str] = []
    excluded_fingerprints = excluded_fingerprints or set()
    duplicate_keys = {
        creator.creator_key for creator in creators
        if creator_fingerprints(creator) & excluded_fingerprints
    }
    eligible = [
        creator for creator in creators
        if creator.record_status == "Outreach Ready" and creator.creator_key not in duplicate_keys
    ]
    low = sorted([creator for creator in eligible if creator.tier == "Low"], key=lambda c: c.lead_score, reverse=True)
    non_low = sorted([creator for creator in eligible if creator.tier in {"Mid", "High"}], key=lambda c: c.lead_score, reverse=True)

    low_needed = math.ceil(target * LOW_SHARE)
    non_low_needed = target - low_needed
    selected_low = low[:low_needed]
    if len(selected_low) < low_needed:
        # Keep the ratio valid even when there are not enough Low-tier creators.
        # Example: with 20 Low creators, at most 10 non-Low creators may be selected
        # because 20 / 30 is still above 65%.
        max_non_low_for_ratio = math.floor(len(selected_low) * (1 - LOW_SHARE) / LOW_SHARE)
        selected_non_low = non_low[: min(max_non_low_for_ratio, target - len(selected_low))]
    else:
        selected_non_low = non_low[:non_low_needed]
    selected = selected_low + selected_non_low

    # A Mid/High shortage may be filled with additional Low-tier creators because the
    # business rule is a minimum 65% Low share.
    if len(selected) < target and len(selected_low) >= low_needed:
        selected_keys = {creator.creator_key for creator in selected}
        extra_low = [creator for creator in low if creator.creator_key not in selected_keys]
        selected.extend(extra_low[: target - len(selected)])

    if excluded_fingerprints:
        warnings.append(f"Duplicates blocked from previous selected batches: {len(duplicate_keys)}.")
    if len(low) < low_needed:
        warnings.append(f"Quota shortage: needed at least {low_needed} Low-tier creators, found {len(low)}.")
    if len(non_low) < non_low_needed:
        warnings.append(f"Mid/High shortage: needed {non_low_needed}, found {len(non_low)}; extra Low-tier creators were used when available.")
    if len(selected) < target:
        warnings.append(
            f"Selected {len(selected)} instead of {target}; the bot did not drop below the 65% Low-tier rule or repeat previous creators."
        )
    return sorted(selected, key=lambda c: (c.tier != "Low", -c.lead_score)), warnings


# -------------------------------- Export -------------------------------------

def flatten_creator(creator: CreatorRecord) -> dict[str, Any]:
    data = asdict(creator)
    data.pop("profiles_json", None)
    data.pop("country_evidence_json", None)
    data.pop("email_evidence_json", None)
    data.pop("contact_evidence_json", None)
    return data


def flatten_profile(profile: ProfileRecord) -> dict[str, Any]:
    data = asdict(profile)
    data["country_evidence"] = " | ".join(f"{e.value}: {e.source_url}" for e in profile.country_evidence)
    data["email_evidence"] = " | ".join(f"{e.value}: {e.source_url}" for e in profile.email_evidence)
    data["contact_evidence"] = " | ".join(f"{e.contact_type}={e.value}: {e.source_url}" for e in profile.contact_evidence)
    data["linked_urls"] = " | ".join(profile.linked_urls)
    data["website_urls"] = " | ".join(profile.website_urls)
    for key in ["titles", "descriptions", "thumbnail_urls"]:
        data[key] = " | ".join(data[key])
    return data


def export_workbook(
    output_path: Path,
    creators: list[CreatorRecord],
    selected: list[CreatorRecord],
    profiles: list[ProfileRecord],
    warnings: list[str],
    db_rows: list[dict[str, Any]],
) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    creator_df = pd.DataFrame([flatten_creator(creator) for creator in creators])
    selected_df = pd.DataFrame([flatten_creator(creator) for creator in selected])
    profile_df = pd.DataFrame([flatten_profile(profile) for profile in profiles])

    if creator_df.empty:
        creator_df = pd.DataFrame(columns=[field.name for field in CreatorRecord.__dataclass_fields__.values()])
    if selected_df.empty:
        selected_df = pd.DataFrame(columns=creator_df.columns)
    if profile_df.empty:
        profile_df = pd.DataFrame(columns=[field.name for field in ProfileRecord.__dataclass_fields__.values()])

    summary_rows = [
        {"Metric": "App version", "Value": APP_VERSION},
        {"Metric": "Creators", "Value": len(creators)},
        {"Metric": "Profiles inspected", "Value": len(profiles)},
        {"Metric": "Selected batch", "Value": len(selected)},
        {"Metric": "Selected Low", "Value": sum(c.tier == "Low" for c in selected)},
        {"Metric": "Selected Mid", "Value": sum(c.tier == "Mid" for c in selected)},
        {"Metric": "Selected High", "Value": sum(c.tier == "High" for c in selected)},
        {"Metric": "Outreach Ready", "Value": sum(c.record_status == "Outreach Ready" for c in creators)},
        {"Metric": "Needs Review", "Value": sum(c.record_status == "Needs Review" for c in creators)},
        {"Metric": "Rejected", "Value": sum(c.record_status == "Rejected" for c in creators)},
    ]
    summary_df = pd.DataFrame(summary_rows)
    warnings_df = pd.DataFrame({"Warning": warnings or ["No run warnings"]})

    country_rows = []
    email_rows = []
    contact_rows = []
    for creator in creators:
        for item in json.loads(creator.country_evidence_json or "[]"):
            country_rows.append({"creator_key": creator.creator_key, "creator_name": creator.creator_name, **item})
        for item in json.loads(creator.email_evidence_json or "[]"):
            email_rows.append({"creator_key": creator.creator_key, "creator_name": creator.creator_name, **item})
        for item in json.loads(creator.contact_evidence_json or "[]"):
            contact_rows.append({"creator_key": creator.creator_key, "creator_name": creator.creator_name, **item})

    tracker_cols = [
        "creator_key", "creator_name", "base_country", "origin_country", "tier", "primary_platform", "primary_followers",
        "niche", "primary_contact_type", "primary_contact", "primary_contact_url", "contact_verification",
        "business_email", "youtube_url", "instagram_url", "tiktok_url", "twitch_url",
        "availability_public", "availability_confirmed", "collaboration_status", "outreach_status",
        "assigned_to", "last_contact_date", "next_action", "notes",
    ]
    country_df = pd.DataFrame(country_rows, columns=["creator_key", "creator_name", "value", "source_url", "source_type", "platform"])
    email_df = pd.DataFrame(email_rows, columns=["creator_key", "creator_name", "value", "source_url", "source_type", "platform"])
    contact_df = pd.DataFrame(contact_rows, columns=[
        "creator_key", "creator_name", "contact_type", "value", "source_url",
        "source_type", "platform", "actionable", "business_signal"
    ])

    tracker_df = pd.DataFrame(db_rows)
    for column in tracker_cols:
        if column not in tracker_df.columns:
            tracker_df[column] = ""
    tracker_df = tracker_df[tracker_cols]

    with pd.ExcelWriter(output_path, engine="xlsxwriter") as writer:
        summary_df.to_excel(writer, sheet_name="Summary", index=False)
        selected_df.to_excel(writer, sheet_name="Selected Batch", index=False)
        creator_df.to_excel(writer, sheet_name="Master Creators", index=False)
        for platform in ["YouTube", "Instagram", "TikTok", "Twitch"]:
            profile_df[profile_df["platform"] == platform].to_excel(writer, sheet_name=platform, index=False)
        creator_df[creator_df["record_status"] == "Outreach Ready"].to_excel(writer, sheet_name="Outreach Ready", index=False)
        creator_df[creator_df["record_status"] == "Needs Review"].to_excel(writer, sheet_name="Needs Review", index=False)
        creator_df[creator_df["record_status"] == "Rejected"].to_excel(writer, sheet_name="Rejected", index=False)
        country_df.to_excel(writer, sheet_name="Country Evidence", index=False)
        email_df.to_excel(writer, sheet_name="Email Evidence", index=False)
        contact_df.to_excel(writer, sheet_name="Contact Evidence", index=False)
        tracker_df.to_excel(writer, sheet_name="Outreach Tracker", index=False)
        warnings_df.to_excel(writer, sheet_name="Run Warnings", index=False)

        workbook = writer.book
        header_format = workbook.add_format({
            "bold": True, "font_color": "white", "bg_color": "#111827", "border": 1,
            "text_wrap": True, "valign": "vcenter",
        })
        title_format = workbook.add_format({"bold": True, "font_size": 14, "font_color": "#111827"})
        cell_format = workbook.add_format({"valign": "top", "text_wrap": True, "border": 1, "border_color": "#D1D5DB"})
        integer_format = workbook.add_format({"num_format": "#,##0", "valign": "top", "border": 1, "border_color": "#D1D5DB"})
        percent_format = workbook.add_format({"num_format": "0%", "valign": "top", "border": 1, "border_color": "#D1D5DB"})

        for sheet_name, worksheet in writer.sheets.items():
            worksheet.freeze_panes(1, 0)
            worksheet.autofilter(0, 0, max(0, worksheet.dim_rowmax), max(0, worksheet.dim_colmax))
            worksheet.set_row(0, 30)
            source_df = {
                "Summary": summary_df,
                "Selected Batch": selected_df,
                "Master Creators": creator_df,
                "YouTube": profile_df[profile_df["platform"] == "YouTube"],
                "Instagram": profile_df[profile_df["platform"] == "Instagram"],
                "TikTok": profile_df[profile_df["platform"] == "TikTok"],
                "Twitch": profile_df[profile_df["platform"] == "Twitch"],
                "Outreach Ready": creator_df[creator_df["record_status"] == "Outreach Ready"],
                "Needs Review": creator_df[creator_df["record_status"] == "Needs Review"],
                "Rejected": creator_df[creator_df["record_status"] == "Rejected"],
                "Country Evidence": country_df,
                "Email Evidence": email_df,
                "Contact Evidence": contact_df,
                "Outreach Tracker": tracker_df,
                "Run Warnings": warnings_df,
            }[sheet_name]
            for col_num, column in enumerate(source_df.columns):
                worksheet.write(0, col_num, column, header_format)
                max_len = max([len(str(column))] + [len(str(value)) for value in source_df[column].head(150).fillna("")])
                width = min(max(max_len + 2, 12), 42)
                fmt = integer_format if any(word in column.lower() for word in ("followers", "views", "score", "posts", "sources")) else cell_format
                if "ratio" in column.lower():
                    fmt = percent_format
                worksheet.set_column(col_num, col_num, width, fmt)

            if "record_status" in source_df.columns and not source_df.empty:
                col = source_df.columns.get_loc("record_status")
                worksheet.conditional_format(1, col, len(source_df), col, {
                    "type": "text", "criteria": "containing", "value": "Outreach Ready",
                    "format": workbook.add_format({"bg_color": "#DCFCE7", "font_color": "#166534"}),
                })
                worksheet.conditional_format(1, col, len(source_df), col, {
                    "type": "text", "criteria": "containing", "value": "Rejected",
                    "format": workbook.add_format({"bg_color": "#FEE2E2", "font_color": "#991B1B"}),
                })

        # Small visual summary chart.
        chart = workbook.add_chart({"type": "column"})
        chart.add_series({
            "name": "Selected creators",
            "categories": "=Summary!$A$6:$A$8",
            "values": "=Summary!$B$6:$B$8",
        })
        chart.set_title({"name": "Selected Tier Mix"})
        chart.set_legend({"none": True})
        writer.sheets["Summary"].insert_chart("D2", chart, {"x_scale": 1.2, "y_scale": 1.1})


def configure_runtime_search(args: argparse.Namespace) -> tuple[list[Any], tuple[str, ...], tuple[str, ...]]:
    country_specs = resolve_countries(args.countries)
    platforms = normalize_platforms(args.platforms)
    if getattr(args, "tiktok_mode", "discovery") == "disabled":
        platforms = tuple(platform for platform in platforms if platform != "TikTok")
        if not platforms:
            raise ValueError("TikTok is disabled and no other platform is selected.")
    niches = normalize_niches(args.niches)

    APPROVED_COUNTRIES.clear()
    APPROVED_COUNTRIES.update(runtime_country_registry(country_specs))

    YOUTUBE_SEARCH_JOBS.clear()
    if "YouTube" in platforms:
        for spec in country_specs:
            primary_name = spec.search_names[0]
            YOUTUBE_SEARCH_JOBS.append({"country": spec.code, "query": f"{primary_name} content creator"})
            YOUTUBE_SEARCH_JOBS.append({"country": spec.code, "query": f"{primary_name} YouTuber"})
            for niche in niches[:2]:
                YOUTUBE_SEARCH_JOBS.append({"country": spec.code, "query": f"{primary_name} {niche} creator"})

    desired_web = {
        "Instagram": "instagram.com",
        "TikTok": "tiktok.com",
        "Twitch": "twitch.tv",
    }
    WEB_DISCOVERY_PLATFORMS.clear()
    for platform in platforms:
        if platform in desired_web:
            WEB_DISCOVERY_PLATFORMS[platform] = desired_web[platform]

    WEB_DISCOVERY_TERMS.clear()
    WEB_DISCOVERY_TERMS.extend(["content creator"] + [f"{niche} creator" for niche in niches])
    # Deduplicate while preserving order and cap query growth.
    WEB_DISCOVERY_TERMS[:] = list(dict.fromkeys(WEB_DISCOVERY_TERMS))[:5]
    return country_specs, platforms, niches


# -------------------------------- Pipeline -----------------------------------

def inspect_candidate(candidate: Candidate, inspectors: dict[str, Any]) -> ProfileRecord:
    inspector = inspectors.get(candidate.platform)
    if not inspector:
        return ProfileRecord(
            platform=candidate.platform, username=candidate.username, url=candidate.url,
            inspection_status="Error", inspection_notes="No inspector configured", checked_at=now_iso(),
        )
    profile = inspector.inspect(candidate)
    if profile.followers is None and candidate.manual_followers is not None:
        profile.followers = candidate.manual_followers
        profile.followers_source = "Manual seed"
    return enrich_profile_with_websites(profile)


def refresh_cached_profile(profile: ProfileRecord, candidate: Candidate) -> ProfileRecord:
    profile.discovery_text = " | ".join(filter(None, [profile.discovery_text, candidate.discovery_text]))
    profile.expected_country = candidate.expected_country or profile.expected_country
    merged_expected = list(profile.expected_countries)
    for code in [profile.expected_country, candidate.expected_country, *candidate.expected_countries]:
        if code and code not in merged_expected:
            merged_expected.append(code)
    profile.expected_countries = merged_expected
    profile.country_evidence = [
        evidence for evidence in profile.country_evidence
        if not evidence.source_type.startswith("Discovery result")
    ]
    profile.country_evidence.extend(
        country_evidence_from_text(candidate.discovery_text, candidate.url, "Discovery result", candidate.platform)
    )
    return profile


def run_pipeline(args: argparse.Namespace) -> int:
    load_dotenv()
    try:
        country_specs, platforms, niches = configure_runtime_search(args)
    except ValueError as error:
        print(f"ERROR: {error}")
        return 1

    api_key = clean_text(os.getenv("YOUTUBE_API_KEY"))
    if "YouTube" in platforms and (not api_key or api_key == "PASTE_YOUR_KEY_HERE"):
        print("ERROR: YouTube is selected, but YOUTUBE_API_KEY is missing from .env.")
        return 1

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    database = Database(output_dir / "shadetools_creators.db")
    run_id = database.start_run()
    warnings: list[str] = []

    try:
        youtube = build_youtube(api_key) if "YouTube" in platforms else None
        candidates = load_seed_candidates(Path(args.seeds), warnings)
        candidates = [candidate for candidate in candidates if candidate.platform in platforms]
        if "YouTube" in platforms and not args.skip_youtube_discovery:
            candidates.extend(discover_youtube(youtube, args.youtube_results, warnings))
        if WEB_DISCOVERY_PLATFORMS and not args.skip_web_discovery and args.web_results > 0:
            candidates.extend(discover_web(args.web_results, warnings))
        candidates = [candidate for candidate in dedupe_candidates(candidates) if candidate.platform in platforms]
        prior_fingerprints = database.previous_selected_fingerprints() if args.exclude_previous else set()
        if prior_fingerprints:
            before_count = len(candidates)
            candidates = [
                candidate for candidate in candidates
                if f"profile:{candidate.platform.casefold()}:{candidate.username.casefold().lstrip('@')}" not in prior_fingerprints
            ]
            blocked_early = before_count - len(candidates)
            if blocked_early:
                warnings.append(f"Previously selected profiles skipped before inspection: {blocked_early}.")
        print(f"SEARCH_COUNTRIES: {', '.join(spec.name for spec in country_specs)}")
        print(f"SEARCH_PLATFORMS: {', '.join(platforms)}")
        print(f"SEARCH_NICHES: {', '.join(niches)}")
        print(f"Unique initial profile candidates: {len(candidates)}")

        per_platform: dict[str, list[Candidate]] = defaultdict(list)
        for candidate in candidates:
            per_platform[candidate.platform].append(candidate)
        capped: list[Candidate] = []
        initial_profile_budget = max(20, math.floor(args.max_profiles * 0.70))
        selected_platform_count = max(1, len(platforms))
        platform_cap = max(8, math.ceil(initial_profile_budget / selected_platform_count))
        used_candidate_keys: set[tuple[str, str]] = set()
        for platform in platforms:
            for candidate in per_platform.get(platform, [])[:platform_cap]:
                capped.append(candidate)
                used_candidate_keys.add((candidate.platform, candidate.username.lower()))
        if len(capped) < initial_profile_budget:
            for candidate in candidates:
                key = (candidate.platform, candidate.username.lower())
                if key not in used_candidate_keys:
                    capped.append(candidate)
                    used_candidate_keys.add(key)
                    if len(capped) >= initial_profile_budget:
                        break
        candidates = capped[:initial_profile_budget]

        inspectors: dict[str, Any] = {}
        if "YouTube" in platforms and youtube is not None:
            inspectors["YouTube"] = YouTubeInspector(youtube)
        if "Instagram" in platforms:
            inspectors["Instagram"] = InstagramInspector()
        if "TikTok" in platforms:
            inspectors["TikTok"] = (
                YtDlpInspector("TikTok") if args.tiktok_mode == "deep" else DiscoveryOnlyInspector("TikTok")
            )
        if "Twitch" in platforms:
            inspectors["Twitch"] = YtDlpInspector("Twitch")

        profiles: list[ProfileRecord] = []
        seen: set[tuple[str, str]] = set()
        for index, candidate in enumerate(candidates, 1):
            key = (candidate.platform, candidate.username.lower())
            if key in seen:
                continue
            seen.add(key)
            cached_profile = database.get_cached_profile(candidate.platform, candidate.username)
            if cached_profile is not None:
                print(f"[{index}/{len(candidates)}] Reusing saved {candidate.platform}: {candidate.username}")
                profile = refresh_cached_profile(cached_profile, candidate)
            else:
                print(f"[{index}/{len(candidates)}] Inspecting {candidate.platform}: {candidate.username}")
                profile = inspect_candidate(candidate, inspectors)
                database.upsert_profile(profile)
                time.sleep(REQUEST_DELAY_SECONDS)
            profiles.append(profile)

        linked_candidates = [
            candidate for candidate in discover_linked_candidates(profiles)
            if candidate.platform in platforms
        ]
        remaining_capacity = max(0, args.max_profiles - len(profiles))
        linked_candidates = [
            candidate for candidate in linked_candidates
            if (candidate.platform, candidate.username.lower()) not in seen
        ]
        for offset, candidate in enumerate(linked_candidates[:remaining_capacity], 1):
            cached_profile = database.get_cached_profile(candidate.platform, candidate.username)
            if cached_profile is not None:
                print(f"[Linked {offset}/{min(len(linked_candidates), remaining_capacity)}] Reusing saved {candidate.platform}: {candidate.username}")
                profile = refresh_cached_profile(cached_profile, candidate)
            else:
                print(f"[Linked {offset}/{min(len(linked_candidates), remaining_capacity)}] Inspecting {candidate.platform}: {candidate.username}")
                profile = inspect_candidate(candidate, inspectors)
                database.upsert_profile(profile)
                time.sleep(REQUEST_DELAY_SECONDS)
            profiles.append(profile)
            seen.add((candidate.platform, candidate.username.lower()))

        clusters = cluster_profiles(profiles)
        if args.evidence_budget > 0:
            enrich_promising_clusters(clusters, country_specs, warnings, args.evidence_budget)
            # Persist focused country/contact evidence in the profile cache so the
            # next run can reuse it without repeating the same public checks.
            for cluster in clusters:
                for enriched_profile in cluster:
                    database.upsert_profile(enriched_profile)
        creators: list[CreatorRecord] = []
        for cluster in clusters:
            creator = aggregate_creator(cluster)
            creators.append(creator)
            database.upsert_creator(creator)

        creators.sort(key=lambda creator: (creator.record_status != "Outreach Ready", -creator.lead_score))
        excluded_fingerprints = prior_fingerprints
        selected, quota_warnings = select_exact_batch(creators, args.target, excluded_fingerprints)
        warnings.extend(quota_warnings)
        database.record_selections(run_id, selected)

        output_path = output_dir / "shadetools_creator_leads_v2.xlsx"
        export_workbook(output_path, creators, selected, profiles, warnings, database.creator_rows())
        database.finish_run(run_id, len(candidates), len(profiles), len(creators), len(selected), warnings)

        print("Finished.")
        print(f"Profiles inspected: {len(profiles)}")
        print(f"Creators after cross-platform grouping: {len(creators)}")
        print(f"Outreach Ready: {sum(c.record_status == 'Outreach Ready' for c in creators)}")
        print(f"Selected batch: {len(selected)}")
        print(f"Excel: {output_path.resolve()}")
        print(f"Database: {(output_dir / 'shadetools_creators.db').resolve()}")
        if warnings:
            print(f"Warnings: {len(warnings)} — see the Run Warnings sheet.")
        return 0
    except KeyboardInterrupt:
        print("Stopped by user. Existing database records were kept.")
        return 130
    except HttpError as error:
        print(f"YouTube API error: {safe_http_error(error)}")
        print("The API key is hidden. Check key restrictions, API enablement, and quota.")
        return 2
    except Exception as error:
        print(f"Unexpected error: {type(error).__name__}: {error}")
        return 3
    finally:
        database.close()


def export_existing(args: argparse.Namespace) -> int:
    output_dir = Path(args.output_dir)
    database = Database(output_dir / "shadetools_creators.db")
    try:
        rows = database.creator_rows()
        creators = []
        for row in rows:
            allowed = {name for name in CreatorRecord.__dataclass_fields__}
            creators.append(CreatorRecord(**{key: value for key, value in row.items() if key in allowed}))
        selected, warnings = select_exact_batch(creators, args.target)
        export_workbook(
            output_dir / "shadetools_creator_leads_v2.xlsx",
            creators,
            selected,
            [],
            warnings,
            rows,
        )
        print(f"Exported: {(output_dir / 'shadetools_creator_leads_v2.xlsx').resolve()}")
        return 0
    finally:
        database.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="ShadeTools multi-platform creator lead bot")
    subparsers = parser.add_subparsers(dest="command")

    run_parser = subparsers.add_parser("run", help="Discover, verify, group, score, and export creators")
    run_parser.add_argument("--target", type=int, default=50, help="Requested selected batch size")
    run_parser.add_argument("--countries", default="United Arab Emirates,Qatar,Saudi Arabia", help="Comma-separated country names or ISO codes")
    run_parser.add_argument("--platforms", default="YouTube,Instagram,TikTok,Twitch", help="Comma-separated platforms")
    run_parser.add_argument("--niches", default="Gaming,Technology,Lifestyle", help="Comma-separated niches")
    run_parser.add_argument("--youtube-results", type=int, default=15, help="YouTube results per configured search")
    run_parser.add_argument("--web-results", type=int, default=4, help="Public web results per platform/country/niche search")
    run_parser.add_argument("--max-profiles", type=int, default=160, help="Maximum total platform profiles inspected")
    run_parser.add_argument("--evidence-budget", type=int, default=80, help="Focused country/contact evidence searches for promising creators")
    run_parser.add_argument("--seeds", default="seeds.csv", help="Optional manually supplied profile URLs")
    run_parser.add_argument("--output-dir", default="output", help="Output directory")
    run_parser.add_argument("--tiktok-mode", choices=["disabled", "discovery", "deep"], default="discovery")
    run_parser.add_argument("--allow-repeat", action="store_true", help="Allow creators selected in prior batches")
    run_parser.add_argument("--skip-youtube-discovery", action="store_true")
    run_parser.add_argument("--skip-web-discovery", action="store_true")

    export_parser = subparsers.add_parser("export", help="Re-export the existing local database")
    export_parser.add_argument("--target", type=int, default=50)
    export_parser.add_argument("--output-dir", default="output")

    args = parser.parse_args()
    if not args.command:
        args.command = "run"
        args.target = 50
        args.countries = "United Arab Emirates,Qatar,Saudi Arabia"
        args.platforms = "YouTube,Instagram,TikTok,Twitch"
        args.niches = "Gaming,Technology,Lifestyle"
        args.youtube_results = 15
        args.web_results = 4
        args.max_profiles = 160
        args.evidence_budget = 80
        args.seeds = "seeds.csv"
        args.output_dir = "output"
        args.tiktok_mode = "discovery"
        args.allow_repeat = False
        args.skip_youtube_discovery = False
        args.skip_web_discovery = False
    if args.command == "run":
        args.exclude_previous = not args.allow_repeat
    return args


def main() -> int:
    args = parse_args()
    return run_pipeline(args) if args.command == "run" else export_existing(args)


if __name__ == "__main__":
    raise SystemExit(main())
