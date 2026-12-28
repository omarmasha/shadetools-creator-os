import httplib2
from googleapiclient.errors import HttpError

import main
from country_utils import resolve_countries, runtime_country_registry


class FakeRequest:
    def __init__(self, payload=None, error=None):
        self.payload = payload
        self.error = error

    def execute(self):
        if self.error:
            raise self.error
        return self.payload


class FakeResource:
    def __init__(self, callback):
        self.callback = callback

    def list(self, **kwargs):
        return self.callback(kwargs)


class FakeDiscoveryYouTube:
    def search(self):
        return FakeResource(lambda kwargs: FakeRequest({
            "items": [{
                "id": {"channelId": "channel123"},
                "snippet": {"channelId": "channel123", "channelTitle": "Jordan Gamer"},
            }]
        }))


class FakeInspectorYouTube:
    def channels(self):
        return FakeResource(lambda kwargs: FakeRequest({
            "items": [{
                "id": "channel123",
                "snippet": {
                    "title": "UAE Creator",
                    "customUrl": "@uaecreator",
                    "description": "UAE creator. Business: creator@example.com",
                },
                "statistics": {"subscriberCount": "250000", "hiddenSubscriberCount": False},
                "contentDetails": {"relatedPlaylists": {"uploads": "missing-playlist"}},
                "brandingSettings": {"channel": {"country": "AE"}},
            }]
        }))

    def playlistItems(self):
        response = httplib2.Response({"status": "404"})
        error = HttpError(response, b'{"error":{"message":"playlist not found"}}')
        return FakeResource(lambda kwargs: FakeRequest(error=error))

    def videos(self):
        raise AssertionError("videos() should not be called after a missing playlist")


def test_youtube_discovery_uses_runtime_country_code():
    specs = resolve_countries("Jordan")
    main.APPROVED_COUNTRIES.clear()
    main.APPROVED_COUNTRIES.update(runtime_country_registry(specs))
    main.YOUTUBE_SEARCH_JOBS.clear()
    main.YOUTUBE_SEARCH_JOBS.append({"country": "JO", "query": "Jordan gaming creator"})
    warnings = []
    candidates = main.discover_youtube(FakeDiscoveryYouTube(), 1, warnings)
    assert not warnings
    assert len(candidates) == 1
    assert candidates[0].expected_country == "JO"
    assert candidates[0].platform_id == "channel123"


def test_missing_youtube_upload_playlist_does_not_stop_creator_inspection():
    specs = resolve_countries("UAE")
    main.APPROVED_COUNTRIES.clear()
    main.APPROVED_COUNTRIES.update(runtime_country_registry(specs))
    candidate = main.Candidate(
        platform="YouTube",
        url="https://youtube.com/channel/channel123",
        username="channel123",
        platform_id="channel123",
        expected_country="AE",
        discovery_text="UAE content creator",
    )
    record = main.YouTubeInspector(FakeInspectorYouTube()).inspect(candidate)
    assert record.followers == 250000
    assert record.inspection_status == "OK"
    assert "playlist unavailable" in record.inspection_notes.lower()
