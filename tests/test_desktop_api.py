from desktop_api import DesktopAPI


def make_api_without_init():
    return object.__new__(DesktopAPI)


def test_target_validation():
    api = make_api_without_init()
    assert api.validate_target("50")["value"] == 50
    assert api.validate_target("zero")["ok"] is False


def test_country_validation_accepts_custom_mixed_case():
    api = make_api_without_init()
    result = api.validate_countries("jOrDaN, EgYpT")
    assert result["ok"]
    assert result["codes"] == ["JO", "EG"]


def test_platform_validation_accepts_all_keyword():
    api = make_api_without_init()
    result = api.validate_platforms("all")
    assert result["ok"]
    assert result["value"] == ["YouTube", "Instagram", "TikTok", "Twitch"]
