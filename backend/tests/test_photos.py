"""Photo pipeline with the vision call mocked: trust scoring, EXIF stripping, rejections."""
import asyncio
import io

import pytest
from PIL import Image

from app import photos
from app.db import init_db


def _jpeg(exif: bool = True) -> bytes:
    img = Image.new("RGB", (800, 600), (120, 140, 160))
    buf = io.BytesIO()
    if exif:
        ex = Image.Exif()
        ex[0x010F] = "TestPhone"  # Make: must not survive re-encoding
        img.save(buf, "JPEG", exif=ex.tobytes())
    else:
        img.save(buf, "JPEG")
    return buf.getvalue()


LABELS = {"safe": True, "is_outdoor_weather": True, "condition": "rain", "intensity": "moderate", "hazards": [],
          "time_of_day": "day", "blur_boxes": [[100, 100, 300, 300]], "description": "Rain over a street."}


@pytest.fixture
def vision(monkeypatch, tmp_path):
    from app.config import settings
    monkeypatch.setattr(settings, "db_path", tmp_path / "test.db")
    monkeypatch.setattr(photos, "PHOTO_DIR", tmp_path / "photos")
    init_db()
    result = dict(LABELS)

    async def fake(jpeg):
        return dict(result)

    monkeypatch.setattr(photos, "_vision", fake)
    monkeypatch.setattr(photos, "_forecast_row", lambda lid, at: {"precip_mm": 2.0, "precip_prob": 80, "weather_code": 63,
                                                                   "cloud_pct": 90, "visibility_m": 8000})
    return result


def upload(data, **kw):
    args = dict(lat=13.35, lon=74.78, loc_source="device", caption=None, tag=None, uploader="t")
    args.update(kw)
    return asyncio.run(photos.process_upload(data, **args))


def test_rain_photo_matching_forecast_goes_live(vision):
    out = upload(_jpeg())
    assert out["status"] == "live" and out["trust"] >= 0.7
    assert out["lat"] == 13.35 and out["condition"] == "rain"
    saved = Image.open(photos.PHOTO_DIR / out["url"].rsplit("/", 1)[1])
    assert 0x010F not in saved.getexif()  # EXIF stripped


def test_clear_photo_during_rain_is_not_live(vision):
    vision["condition"] = "clear"
    assert upload(_jpeg())["status"] in ("unverified", "held")


def test_unsafe_and_non_weather_rejected(vision):
    vision["safe"] = False
    with pytest.raises(photos.PhotoRejected):
        upload(_jpeg())
    vision["safe"], vision["is_outdoor_weather"] = True, False
    with pytest.raises(photos.PhotoRejected):
        upload(_jpeg())


def test_not_an_image_rejected(vision):
    with pytest.raises(photos.PhotoRejected):
        upload(b"not an image at all")


def test_missing_location_rejected(vision):
    with pytest.raises(photos.PhotoRejected):
        upload(_jpeg(exif=False), lat=None, lon=None)


def test_trust_penalises_gps_mismatch():
    score, why = photos.trust_score({"condition": "rain"}, {"precip_mm": 3, "precip_prob": 90}, True, True, 45.0)
    assert score < 0.7 and any("km from" in w for w in why)
