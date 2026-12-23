from io import BytesIO

import pytest
from PIL import Image

import main


@pytest.fixture(autouse=True)
def fake_search(use_index):
    use_index([[1, 0]], [1], [1, 0])


def image_bytes(fmt, size=(32, 32), **options):
    buffer = BytesIO()
    Image.new("RGB", size, "red").save(buffer, format=fmt, **options)
    return buffer.getvalue()


def upload(client, contents):
    return client.post("/search", files={"file": ("photo.jpg", contents, "image/jpeg")})


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP", "GIF"])
def test_accepted_formats(client, fmt):
    assert upload(client, image_bytes(fmt)).status_code == 200


def test_mpo_from_phone_cameras_is_accepted(client):
    second = Image.new("RGB", (32, 32), "blue")
    contents = image_bytes("MPO", save_all=True, append_images=[second])
    assert Image.open(BytesIO(contents)).format == "MPO"
    assert upload(client, contents).status_code == 200


def test_empty_file(client):
    response = upload(client, b"")
    assert response.status_code == 400
    assert "empty" in response.json()["detail"]


def test_not_an_image(client):
    response = upload(client, b"these are not pixels")
    assert response.status_code == 400
    assert "JPEG, PNG, WEBP or GIF" in response.json()["detail"]


def test_unaccepted_format(client):
    response = upload(client, image_bytes("BMP"))
    assert response.status_code == 400
    assert "JPEG, PNG, WEBP or GIF" in response.json()["detail"]


@pytest.mark.parametrize("fmt", ["JPEG", "PNG"])
def test_truncated_file(client, fmt):
    contents = image_bytes(fmt, size=(200, 200))
    response = upload(client, contents[:len(contents) // 2])
    assert response.status_code == 400
    assert "damaged" in response.json()["detail"]


def test_byte_limit(client, monkeypatch):
    contents = image_bytes("PNG")
    monkeypatch.setattr(main, "MAX_UPLOAD_BYTES", len(contents))
    assert upload(client, contents).status_code == 200

    monkeypatch.setattr(main, "MAX_UPLOAD_BYTES", len(contents) - 1)
    response = upload(client, contents)
    assert response.status_code == 413
    assert "MB" in response.json()["detail"]


def test_pixel_limit(client, monkeypatch):
    monkeypatch.setattr(main, "MAX_IMAGE_PIXELS", 100 * 100)
    assert upload(client, image_bytes("PNG", size=(100, 100))).status_code == 200

    response = upload(client, image_bytes("PNG", size=(101, 100)))
    assert response.status_code == 413
    assert "megapixels" in response.json()["detail"]


def test_dimensions_are_checked_before_decoding(client, monkeypatch):
    def decode(img):
        raise AssertionError("an oversized image was decoded")

    monkeypatch.setattr(main.ImageOps, "exif_transpose", decode)
    monkeypatch.setattr(main, "MAX_IMAGE_PIXELS", 100)
    assert upload(client, image_bytes("PNG", size=(11, 10))).status_code == 413


def test_decompression_bomb(client, monkeypatch):
    #Pillow raises this from open() at twice its own limit
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 100)
    assert upload(client, image_bytes("PNG", size=(50, 50))).status_code == 413
