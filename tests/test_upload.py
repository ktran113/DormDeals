import asyncio
import time
from io import BytesIO

import httpx
import pytest
from PIL import Image
from starlette.datastructures import UploadFile

import main
import uploads
from conftest import pad


@pytest.fixture
def seen(client):
    """The images that reach the encoder."""
    images = []

    def encode(img):
        images.append(img)
        return pad([1, 0])

    main.app.dependency_overrides[main.get_encoder] = lambda: encode
    return images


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
    monkeypatch.setattr(uploads, "MAX_UPLOAD_BYTES", len(contents))
    assert upload(client, contents).status_code == 200

    monkeypatch.setattr(uploads, "MAX_UPLOAD_BYTES", len(contents) - 1)
    response = upload(client, contents)
    assert response.status_code == 413
    assert "MB" in response.json()["detail"]


def test_pixel_limit(client, monkeypatch):
    monkeypatch.setattr(uploads, "MAX_IMAGE_PIXELS", 100 * 100)
    assert upload(client, image_bytes("PNG", size=(100, 100))).status_code == 200

    response = upload(client, image_bytes("PNG", size=(101, 100)))
    assert response.status_code == 413
    assert "megapixels" in response.json()["detail"]


def test_dimensions_are_checked_before_decoding(client, monkeypatch):
    def decode(img):
        raise AssertionError("an oversized image was decoded")

    monkeypatch.setattr(uploads.ImageOps, "exif_transpose", decode)
    monkeypatch.setattr(uploads, "MAX_IMAGE_PIXELS", 100)
    assert upload(client, image_bytes("PNG", size=(11, 10))).status_code == 413


def test_decompression_bomb(client, monkeypatch):
    #Pillow raises this from open() at twice its own limit
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 100)
    assert upload(client, image_bytes("PNG", size=(50, 50))).status_code == 413


def test_other_parsers_are_never_run(client, monkeypatch):
    #Pillow's XBM parser is one of those a tiny file can stall
    Image.init()
    ran = []
    _, accept = Image.OPEN["XBM"]
    monkeypatch.setitem(Image.OPEN, "XBM", (lambda *args: ran.append(True), accept))

    response = upload(client, b"#define x_width 1\n#define x_height 1\n")
    assert response.status_code == 400
    assert "JPEG, PNG, WEBP or GIF" in response.json()["detail"]
    assert not ran


def test_decoding_runs_off_the_event_loop(client, monkeypatch):
    real = uploads.decode_upload
    on_loop = []

    def spy(contents):
        try:
            asyncio.get_running_loop()
            on_loop.append(True)
        except RuntimeError:
            on_loop.append(False)
        return real(contents)

    monkeypatch.setattr(uploads, "decode_upload", spy)
    assert upload(client, image_bytes("PNG")).status_code == 200
    assert on_loop == [False]


def test_normal_photos_reach_the_encoder_unchanged(client, seen):
    photo = Image.effect_noise((4032, 3024), 60).convert("RGB")
    buffer = BytesIO()
    photo.save(buffer, format="JPEG")

    assert upload(client, buffer.getvalue()).status_code == 200
    expected = Image.open(BytesIO(buffer.getvalue())).convert("RGB")
    assert seen[0].size == (4032, 3024)
    assert seen[0].tobytes() == expected.tobytes()


def test_large_images_are_scaled_down(client, seen, monkeypatch):
    monkeypatch.setattr(uploads, "MAX_WORKING_EDGE", 100)
    assert upload(client, image_bytes("JPEG", size=(400, 200))).status_code == 200
    assert seen[0].size == (100, 50)


def test_large_palette_images_are_smoothed_when_scaled(client, seen, monkeypatch):
    #one-pixel stripes average to grey; nearest-neighbour would keep black or white
    stripes = Image.new("L", (400, 400))
    stripes.putdata([255 * (x % 2) for _ in range(400) for x in range(400)])
    buffer = BytesIO()
    stripes.convert("P").save(buffer, format="PNG")

    monkeypatch.setattr(uploads, "MAX_WORKING_EDGE", 100)
    assert upload(client, buffer.getvalue()).status_code == 200
    assert 80 < seen[0].getpixel((50, 50))[0] < 175


def test_one_image_is_decoded_at_a_time(client, monkeypatch):
    real = uploads.decode_upload
    active, most = [], []

    def slow(contents):
        active.append(1)
        most.append(len(active))
        time.sleep(0.05)
        active.pop()
        return real(contents)

    monkeypatch.setattr(uploads, "decode_upload", slow)
    contents = image_bytes("PNG")

    async def four_at_once():
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            files = {"file": ("p.png", contents, "image/png")}
            return await asyncio.gather(*(http.post("/search", files=files) for _ in range(4)))

    assert [r.status_code for r in asyncio.run(four_at_once())] == [200] * 4
    assert max(most) == 1


def test_exif_rotation_is_applied(client, seen):
    exif = Image.Exif()
    exif[0x0112] = 6  #orientation: stored sideways, turn 90 degrees to view
    assert upload(client, image_bytes("JPEG", size=(40, 20), exif=exif)).status_code == 200
    assert seen[0].size == (20, 40)


def test_exif_rotation_survives_scaling_down(client, seen, monkeypatch):
    exif = Image.Exif()
    exif[0x0112] = 6
    monkeypatch.setattr(uploads, "MAX_WORKING_EDGE", 100)
    assert upload(client, image_bytes("JPEG", size=(400, 200), exif=exif)).status_code == 200
    assert seen[0].size == (50, 100)


@pytest.mark.parametrize("mode, fmt", [("RGBA", "PNG"), ("L", "JPEG"), ("P", "GIF")])
def test_encoder_always_gets_rgb(client, seen, mode, fmt):
    buffer = BytesIO()
    Image.new(mode, (32, 32)).save(buffer, format=fmt)
    assert upload(client, buffer.getvalue()).status_code == 200
    assert seen[0].mode == "RGB"


def test_the_upload_is_never_read_without_a_limit(client, monkeypatch):
    real = UploadFile.read
    sizes = []

    async def spy(self, size=-1):
        sizes.append(size)
        return await real(self, size)

    monkeypatch.setattr(UploadFile, "read", spy)
    assert upload(client, image_bytes("PNG")).status_code == 200
    assert sizes == [uploads.MAX_UPLOAD_BYTES + 1]
