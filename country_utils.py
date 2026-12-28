from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import pycountry


DEFAULT_COUNTRY_INPUTS = ["United Arab Emirates", "Qatar", "Saudi Arabia"]

# User-friendly aliases. Keys are normalized to lowercase.
ALIASES: dict[str, str] = {
    "uae": "AE",
    "u.a.e": "AE",
    "emirates": "AE",
    "united arab emirates": "AE",
    "dubai": "AE",
    "abu dhabi": "AE",
    "الإمارات": "AE",
    "الامارات": "AE",
    "ksa": "SA",
    "saudi": "SA",
    "saudi arabia": "SA",
    "kingdom of saudi arabia": "SA",
    "السعودية": "SA",
    "المملكة العربية السعودية": "SA",
    "qatar": "QA",
    "doha": "QA",
    "قطر": "QA",
    "usa": "US",
    "u.s.a": "US",
    "united states": "US",
    "united states of america": "US",
    "america": "US",
    "uk": "GB",
    "u.k": "GB",
    "united kingdom": "GB",
    "britain": "GB",
    "great britain": "GB",
    "england": "GB",
    "south korea": "KR",
    "korea": "KR",
    "north korea": "KP",
    "russia": "RU",
    "iran": "IR",
    "syria": "SY",
    "palestine": "PS",
    "ivory coast": "CI",
    "czech republic": "CZ",
    "turkey": "TR",
    "türkiye": "TR",
}

# Extra search and location signals for the three default markets.
DEFAULT_MARKET_EXTRAS: dict[str, dict[str, list[str]]] = {
    "AE": {
        "search_names": ["United Arab Emirates", "UAE", "Dubai", "Abu Dhabi", "الإمارات"],
        "signals": [
            "united arab emirates", "uae", "dubai", "abu dhabi", "sharjah", "ajman",
            "الإمارات", "الامارات", "إماراتي", "إماراتية", "دبي", "أبوظبي", "ابوظبي", "الشارقة", "عجمان",
        ],
    },
    "SA": {
        "search_names": ["Saudi Arabia", "Saudi", "KSA", "Riyadh", "Jeddah", "السعودية"],
        "signals": [
            "saudi arabia", "saudi", "ksa", "riyadh", "jeddah", "dammam", "khobar",
            "السعودية", "سعودي", "سعودية", "الرياض", "جدة", "الدمام", "الخبر",
        ],
    },
    "QA": {
        "search_names": ["Qatar", "Doha", "قطر"],
        "signals": ["qatar", "doha", "قطر", "قطري", "قطرية", "الدوحة"],
    },
}


@dataclass(frozen=True)
class CountrySpec:
    code: str
    name: str
    search_names: tuple[str, ...]
    signals: tuple[str, ...]
    raw_input: str

    def as_runtime_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "search_names": list(self.search_names),
            "signals": list(self.signals),
        }


def _clean(value: str) -> str:
    return " ".join(str(value or "").strip().split())


def _lookup_country(raw: str):
    normalized = _clean(raw)
    if not normalized:
        raise ValueError("Country name cannot be empty.")

    alias_code = ALIASES.get(normalized.casefold())
    if alias_code:
        country = pycountry.countries.get(alpha_2=alias_code)
        if country:
            return country

    # Alpha-2 / alpha-3 codes and official/common names.
    try:
        return pycountry.countries.lookup(normalized)
    except LookupError as exc:
        raise ValueError(
            f"Unknown country '{raw}'. Use a country name or ISO code such as UAE, Qatar, KSA, Jordan, US, or GB."
        ) from exc


def resolve_country(raw: str) -> CountrySpec:
    country = _lookup_country(raw)
    code = country.alpha_2
    canonical_name = getattr(country, "common_name", None) or country.name

    search_names: list[str] = [canonical_name]
    signals: list[str] = [canonical_name.casefold()]

    official_name = getattr(country, "official_name", None)
    if official_name and official_name not in search_names:
        search_names.append(official_name)
        signals.append(official_name.casefold())

    raw_clean = _clean(raw)
    if len(raw_clean) > 2 and raw_clean.casefold() not in {name.casefold() for name in search_names}:
        search_names.append(raw_clean)
        signals.append(raw_clean.casefold())

    extras = DEFAULT_MARKET_EXTRAS.get(code, {})
    search_names.extend(extras.get("search_names", []))
    signals.extend(extras.get("signals", []))

    # Preserve order while deduplicating case-insensitively.
    dedup_search: list[str] = []
    seen_search: set[str] = set()
    for value in search_names:
        cleaned = _clean(value)
        key = cleaned.casefold()
        if cleaned and key not in seen_search:
            seen_search.add(key)
            dedup_search.append(cleaned)

    dedup_signals: list[str] = []
    seen_signals: set[str] = set()
    for value in signals:
        cleaned = _clean(value).casefold()
        # Avoid unsafe two-letter substring signals such as "us".
        if len(cleaned) < 3:
            continue
        if cleaned and cleaned not in seen_signals:
            seen_signals.add(cleaned)
            dedup_signals.append(cleaned)

    return CountrySpec(
        code=code,
        name=canonical_name,
        search_names=tuple(dedup_search),
        signals=tuple(dedup_signals),
        raw_input=raw_clean,
    )


def split_country_input(value: str | Iterable[str] | None) -> list[str]:
    if value is None:
        return list(DEFAULT_COUNTRY_INPUTS)
    if isinstance(value, str):
        normalized = value.replace(";", ",").replace("\n", ",")
        items = [item.strip() for item in normalized.split(",") if item.strip()]
    else:
        items = [_clean(item) for item in value if _clean(item)]
    return items or list(DEFAULT_COUNTRY_INPUTS)


def resolve_countries(value: str | Iterable[str] | None) -> list[CountrySpec]:
    specs: list[CountrySpec] = []
    seen: set[str] = set()
    for raw in split_country_input(value):
        spec = resolve_country(raw)
        if spec.code not in seen:
            seen.add(spec.code)
            specs.append(spec)
    if not specs:
        raise ValueError("At least one valid country is required.")
    return specs


def runtime_country_registry(specs: Iterable[CountrySpec]) -> dict[str, dict[str, object]]:
    return {spec.code: spec.as_runtime_dict() for spec in specs}


def display_country_list(specs: Iterable[CountrySpec]) -> str:
    return ", ".join(spec.name for spec in specs)
