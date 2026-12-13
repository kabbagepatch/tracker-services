from unittest.mock import MagicMock, patch

import httpx2 as httpx
import pytest
from fastapi import FastAPI, status
from fastapi.testclient import TestClient
from fastapi_cache import FastAPICache
from fastapi_cache.backends.inmemory import InMemoryBackend

from dependencies.firebase_auth import verify_app_check, verify_user
from schemas.discogs import DiscogsAlbum, DiscogsRelease, Track

from ..discogs import get_discogs_album, get_discogs_release, limiter, router

app = FastAPI()
app.include_router(router)
client = TestClient(app)

mock_user = {
    "uid": "user678",
    "name": "Test User",
    "email": "testuser@example.com",
    "is_guest": False,
    "user_data": { "uid": "user678", "name": "Test User", "email": "testuser@example.com" }
}
mock_discogs_release = DiscogsRelease(
    id=999,
    master_id=555,
    album="Test Vinyl",
    artist="Test Artist",
    n_sides=2,
    disc_color_text="Black",
)
mock_discogs_release_full = DiscogsRelease(
    id=999,
    master_id=555,
    album="Test Vinyl",
    artist="Test Artist",
    n_sides=4,
    genres=["Pop", "Rock"],
    published=2025,
    image_url="http://example.com/release-image.jpg",
    tracks=[Track(
        position="D1",
        type_="track",
        title="Test Track",
        duration="3:45"
    )],
    disc_color_text="Orange marbled",
    barcode="1234567890",
)
mock_discogs_album = DiscogsAlbum(
    id=555,
    album="Test Vinyl",
    artist="Test Artist",
    published=2019,
    genres=["Pop", "Rock"],
    image_url="http://example.com/album-image.jpg",
)

@pytest.fixture(autouse=True)
def run_before_each_test():
    limiter.enabled = False
    FastAPICache.init(InMemoryBackend(), enable=False)
    app.dependency_overrides[verify_user] = lambda: mock_user
    app.dependency_overrides[verify_app_check] = lambda: True
    yield
    app.dependency_overrides.clear()
    FastAPICache.reset()
    limiter.enabled = True

@pytest.fixture
def mock_Client():
    with patch("dependencies.image_colors.httpx.Client") as mock:
        yield mock

@pytest.fixture
def mock_client(mock_Client):
    return mock_Client.return_value.__enter__.return_value

@patch("routers.discogs.get_settings")
def test_get_discogs_release(mock_get_settings, mock_Client, mock_client):
    mock_release_result = {
        "id": 999,
        "master_id": 555,
        "title": "Test Vinyl",
        "artists": [{"name": "Test Artist"}],
    }
    mock_client.get.return_value.json.return_value = mock_release_result

    result = get_discogs_release(999)

    assert result == mock_discogs_release
    assert mock_client.get.call_args.args[0] == "https://api.discogs.com/releases/999"

@patch("routers.discogs.get_settings")
def test_get_discogs_release_full(mock_get_settings, mock_Client, mock_client):
    mock_release_result = {
        "id": 999,
        "master_id": 555,
        "title": "Test Vinyl",
        "artists": [{"name": "Test Artist"}],
        "year": 2025,
        "genres": ["Pop", "Rock"],
        "images": [{"uri": "http://example.com/release-image.jpg"}],
        "formats": [{"text": "Orange marbled"}],
        "identifiers": [{"value": "1234567890"}],
        "tracklist": [{"position": "D1", "type_": "track", "title": "Test Track", "duration": "3:45"}],
    }
    mock_client.get.return_value.json.return_value = mock_release_result

    result = get_discogs_release(999)

    assert result == mock_discogs_release_full
    assert mock_client.get.call_args.args[0] == "https://api.discogs.com/releases/999"

@patch("routers.discogs.get_settings")
def test_get_discogs_release_numeric_track_position(mock_get_settings, mock_Client, mock_client):
    mock_release_result = {
        "id": 999,
        "master_id": 555,
        "title": "Test Vinyl",
        "artists": [{"name": "Test Artist"}],
        "formats": [],
        "tracklist": [{"position": "1", "type_": "track", "title": "Test Track", "duration": "3:45"}],
    }
    mock_client.get.return_value.json.return_value = mock_release_result

    result = get_discogs_release(999)

    assert result and result.model_dump() == {**mock_discogs_release.model_dump(), "tracks": [{"position": "1", "type_": "track", "title": "Test Track", "duration": "3:45"}]}
    assert mock_client.get.call_args.args[0] == "https://api.discogs.com/releases/999"

@patch("routers.discogs.get_settings")
def test_get_discogs_release_http_error(mock_get_settings, mock_Client, mock_client):
    mock_client.get.return_value.raise_for_status.side_effect = httpx.HTTPStatusError("Error", request=MagicMock(), response=MagicMock())

    result = get_discogs_release(999)

    assert result is None
    assert mock_client.get.call_args.args[0] == "https://api.discogs.com/releases/999"

@patch("routers.discogs.get_settings")
def test_get_discogs_release_error(mock_get_settings, mock_Client, mock_client):
    mock_client.get.return_value.raise_for_status.side_effect = httpx.TimeoutException("Error", request=MagicMock())

    result = get_discogs_release(999)

    assert result is None
    assert mock_client.get.call_args.args[0] == "https://api.discogs.com/releases/999"


@patch("routers.discogs.get_settings")
def test_get_discogs_album(mock_get_settings, mock_Client, mock_client):
    mock_album_result = {
        "id": 555,
        "title": "Test Vinyl",
        "artists": [{"name": "Test Artist"}],
        "year": 2019,
        "genres": ["Pop", "Rock"],
        "images": [{"uri": "http://example.com/album-image.jpg"}],
    }
    mock_client.get.return_value.json.return_value = mock_album_result

    result = get_discogs_album(555)

    assert result == mock_discogs_album
    assert mock_client.get.call_args.args[0] == "https://api.discogs.com/masters/555"

@patch("routers.discogs.get_settings")
def test_get_discogs_album_http_error(mock_get_settings, mock_Client, mock_client):
    mock_client.get.return_value.raise_for_status.side_effect = httpx.HTTPStatusError("Error", request=MagicMock(), response=MagicMock())

    result = get_discogs_album(555)

    assert result is None
    assert mock_client.get.call_args.args[0] == "https://api.discogs.com/masters/555"

@patch("routers.discogs.get_settings")
def test_get_discogs_album_error(mock_get_settings, mock_Client, mock_client):
    mock_client.get.return_value.raise_for_status.side_effect = httpx.TimeoutException("Error", request=MagicMock())

    result = get_discogs_album(555)

    assert result is None
    assert mock_client.get.call_args.args[0] == "https://api.discogs.com/masters/555"
 
@patch("routers.discogs.get_discogs_release")
def test_get_release(mock_get_discogs_release):
    mock_get_discogs_release.return_value = mock_discogs_release

    response = client.get("/vinyls/release/999")
    
    assert response.status_code == 200
    assert response.json() == mock_discogs_release.model_dump()

@patch("routers.discogs.get_discogs_release")
def test_get_release_not_found(mock_get_discogs_release):
    mock_get_discogs_release.return_value = None

    response = client.get("/vinyls/release/999")
    
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json() == {"detail": "Release not found"}

@patch("routers.discogs.get_discogs_album")
def test_get_album(mock_get_discogs_album):
    mock_get_discogs_album.return_value = mock_discogs_album

    response = client.get("/vinyls/album/555")
    
    assert response.status_code == 200
    assert response.json() == mock_discogs_album.model_dump()

@patch("routers.discogs.get_discogs_album")
def test_get_album_not_found(mock_get_discogs_album):
    mock_get_discogs_album.return_value = None

    response = client.get("/vinyls/album/555")
    
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json() == {"detail": "Album not found"}

@patch("routers.discogs.get_settings")
def test_search_discogs(mock_get_settings, mock_Client, mock_client):
    mock_search_result = {
        "id": 999,
        "master_id": 555,
        "title": "Carly Rae Jepsen",
        "year": 2015,
        "genre": ["Pop"],
        "cover_image": "http://example.com/image.jpg",
        "formats": [{"text": "Black"}],
        "barcode": ["1234567890123"]
    }
    mock_client.get.return_value.json.return_value = {
        "results": [mock_search_result]
    }

    response = client.get("/vinyls/search?term=Carly")
    
    assert response.status_code == 200
    assert response.json() == [{
        "release_id": 999,
        "master_id": 555,
        "title": "Carly Rae Jepsen",
        "published": 2015,
        "genres": ["Pop"],
        "image_url": "http://example.com/image.jpg",
        "disc_color_text": "Black",
        "barcode": "1234567890123"
    }]

@patch("routers.discogs.get_settings")
def test_search_discogs_empty(mock_get_settings, mock_Client, mock_client):
    response = client.get("/vinyls/search?term=Carly")
    
    assert response.status_code == 200
    assert response.json() == []

def test_search_discogs_no_user_data():
    app.dependency_overrides[verify_user] = lambda: { "uid": "123" }
    
    response = client.get("/vinyls/search?term=Carly")
    
    assert response.status_code == 500
    assert response.json() == {"detail": "There was an error retrieving your user data. Please try again later."}

@patch("routers.discogs.set_discogs_requests")
@patch("routers.discogs.get_settings")
def test_search_discogs_guest(mock_get_settings, mock_set_discogs_requests, mock_Client, mock_client):
    app.dependency_overrides[verify_user] = lambda: {
        "uid": "user678",
        "is_guest": True,
        "user_data": { "uid": "user678", "anonymous_discogs_requests_remaining": 10 }
    }
    
    response = client.get("/vinyls/search?term=Carly")

    assert response.status_code == 200
    assert response.json() == []
    mock_set_discogs_requests.assert_called_once_with("user678", 9)

@patch("routers.discogs.set_discogs_requests")
@patch("routers.discogs.get_settings")
def test_search_discogs_guest_limit_reached(mock_get_settings, mock_set_discogs_requests, mock_Client, mock_client):
    app.dependency_overrides[verify_user] = lambda: {
        "uid": "user678",
        "is_guest": True,
        "user_data": { "uid": "user678", "anonymous_discogs_requests_remaining": 0 }
    }
    
    response = client.get("/vinyls/search?term=Carly")

    assert response.status_code == 403
    assert response.json() == {"detail":"Guest Discogs requests limit reached."}
    mock_set_discogs_requests.assert_not_called()

@patch("routers.discogs.get_discogs_album")
def test_search_discogs_release_no_term(mock_get_discogs_album):
    mock_get_discogs_album.return_value = mock_discogs_album

    response = client.get("/vinyls/search")
    
    assert response.status_code == 400
    assert response.json() == {"detail": "Search term of at least length 3 is required"}

@patch("routers.discogs.get_discogs_album")
def test_search_discogs_release_short_term(mock_get_discogs_album):
    mock_get_discogs_album.return_value = mock_discogs_album

    response = client.get("/vinyls/search?term=ab")
    
    assert response.status_code == 400
    assert response.json() == {"detail": "Search term of at least length 3 is required"}

@patch("routers.discogs.get_settings")
def test_search_discogs_http_error(mock_get_settings, mock_client):
    mock_client.get.return_value.raise_for_status.side_effect = httpx.HTTPStatusError("Error", request=MagicMock(), response=MagicMock())
    
    response = client.get("/vinyls/search?term=Carly")
    
    assert response.status_code == 500
    assert response.json() == {"detail": "Error getting search results."}

@patch("routers.discogs.get_settings")
def test_search_discogs_error(mock_get_settings, mock_client):
    mock_client.get.return_value.raise_for_status.side_effect = httpx.TimeoutException("Error", request=MagicMock())
    
    response = client.get("/vinyls/search?term=Carly")
    
    assert response.status_code == 502
    assert response.json() == {"detail": "Error getting search results."}
