import pytest

from country_utils import resolve_countries
from search_request import SearchRequest, normalize_platforms


def test_default_countries_are_uae_qatar_ksa():
    specs = resolve_countries(None)
    assert [spec.code for spec in specs] == ["AE", "QA", "SA"]


@pytest.mark.parametrize(
    "value,codes",
    [
        ("uae, qatar, ksa", ["AE", "QA", "SA"]),
        ("UAE, QATAR, KSA", ["AE", "QA", "SA"]),
        ("Uae, QaTaR, KsA", ["AE", "QA", "SA"]),
        ("Jordan, Egypt", ["JO", "EG"]),
        ("US, united kingdom", ["US", "GB"]),
    ],
)
def test_country_names_and_aliases_are_case_insensitive(value, codes):
    assert [spec.code for spec in resolve_countries(value)] == codes


def test_unknown_country_is_rejected_cleanly():
    with pytest.raises(ValueError, match="Unknown country"):
        resolve_countries("NotARealCountry123")


def test_platform_names_are_case_insensitive():
    assert normalize_platforms("youtube, INSTAGRAM, tIkToK") == ("YouTube", "Instagram", "TikTok")


def test_search_request_custom_country_and_defaults():
    request = SearchRequest.create(target=50, countries="jordan", platforms="YouTube", niches="Gaming")
    assert request.target == 50
    assert request.countries[0].code == "JO"
    assert request.exclude_previous is True
    assert request.tiktok_mode == "discovery"


def test_invalid_target_is_rejected():
    with pytest.raises(ValueError):
        SearchRequest.create(target=0)
