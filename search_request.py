from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from country_utils import DEFAULT_COUNTRY_INPUTS, CountrySpec, resolve_countries

SUPPORTED_PLATFORMS = ("YouTube", "Instagram", "TikTok", "Twitch")
DEFAULT_PLATFORMS = ("YouTube", "Instagram", "TikTok", "Twitch")
DEFAULT_NICHES = ("Gaming", "Technology", "Lifestyle")


def _normalize_platform(value: str) -> str:
    lookup = {platform.casefold(): platform for platform in SUPPORTED_PLATFORMS}
    cleaned = str(value or "").strip().casefold()
    if cleaned not in lookup:
        raise ValueError(f"Unsupported platform '{value}'. Supported: {', '.join(SUPPORTED_PLATFORMS)}")
    return lookup[cleaned]


def normalize_platforms(values: Iterable[str] | str | None) -> tuple[str, ...]:
    if values is None:
        return DEFAULT_PLATFORMS
    if isinstance(values, str):
        values = [item.strip() for item in values.replace(";", ",").split(",") if item.strip()]
    result: list[str] = []
    for value in values:
        platform = _normalize_platform(value)
        if platform not in result:
            result.append(platform)
    if not result:
        raise ValueError("Choose at least one platform.")
    return tuple(result)


def normalize_niches(values: Iterable[str] | str | None) -> tuple[str, ...]:
    if values is None:
        return DEFAULT_NICHES
    if isinstance(values, str):
        values = [item.strip() for item in values.replace(";", ",").split(",") if item.strip()]
    result: list[str] = []
    for value in values:
        cleaned = " ".join(str(value or "").strip().split())
        if cleaned and cleaned.casefold() not in {item.casefold() for item in result}:
            result.append(cleaned)
    return tuple(result or DEFAULT_NICHES)


@dataclass(frozen=True)
class SearchRequest:
    target: int = 50
    country_inputs: tuple[str, ...] = field(default_factory=lambda: tuple(DEFAULT_COUNTRY_INPUTS))
    platforms: tuple[str, ...] = DEFAULT_PLATFORMS
    niches: tuple[str, ...] = DEFAULT_NICHES
    youtube_results: int = 15
    web_results: int = 4
    max_profiles: int = 160
    evidence_budget: int = 80
    tiktok_mode: str = "discovery"
    exclude_previous: bool = True
    strict_email: bool = True
    strict_country: bool = True

    def __post_init__(self) -> None:
        if not 1 <= self.target <= 500:
            raise ValueError("Target creator count must be between 1 and 500.")
        if not 1 <= self.youtube_results <= 50:
            raise ValueError("YouTube results per query must be between 1 and 50.")
        if not 0 <= self.web_results <= 20:
            raise ValueError("Web results per query must be between 0 and 20.")
        if not 5 <= self.max_profiles <= 2000:
            raise ValueError("Maximum inspected profiles must be between 5 and 2000.")
        if not 0 <= self.evidence_budget <= 500:
            raise ValueError("Evidence-search budget must be between 0 and 500.")
        if self.tiktok_mode not in {"disabled", "discovery", "deep"}:
            raise ValueError("TikTok mode must be disabled, discovery, or deep.")
        normalize_platforms(self.platforms)
        resolve_countries(self.country_inputs)

    @property
    def countries(self) -> list[CountrySpec]:
        return resolve_countries(self.country_inputs)

    @classmethod
    def create(
        cls,
        target: int = 50,
        countries: Iterable[str] | str | None = None,
        platforms: Iterable[str] | str | None = None,
        niches: Iterable[str] | str | None = None,
        youtube_results: int = 15,
        web_results: int = 4,
        max_profiles: int = 160,
        evidence_budget: int = 80,
        tiktok_mode: str = "discovery",
        exclude_previous: bool = True,
        strict_email: bool = True,
        strict_country: bool = True,
    ) -> "SearchRequest":
        country_specs = resolve_countries(countries)
        normalized_platforms = normalize_platforms(platforms)
        normalized_niches = normalize_niches(niches)
        return cls(
            target=int(target),
            country_inputs=tuple(spec.raw_input or spec.name for spec in country_specs),
            platforms=normalized_platforms,
            niches=normalized_niches,
            youtube_results=int(youtube_results),
            web_results=int(web_results),
            max_profiles=int(max_profiles),
            evidence_budget=int(evidence_budget),
            tiktok_mode=tiktok_mode,
            exclude_previous=bool(exclude_previous),
            strict_email=bool(strict_email),
            strict_country=bool(strict_country),
        )
