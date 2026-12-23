from io import BytesIO

import pytest
from PIL import Image
from PIL.PngImagePlugin import PngInfo

import photos

SECRET = b"38.9869,-76.9426"
GPS_IFD = 0x8825
XMP = b'<x:xmpmeta xmlns:x="adobe:ns:meta/">' + SECRET + b"</x:xmpmeta>"


def exif_with_gps():
    exif = Image.Exif()
    exif[0x010F] = SECRET.decode()  #camera maker
    exif[GPS_IFD] = {1: "N", 2: (38.0, 59.0, 12.84), 3: "W", 4: (76.0, 56.0, 33.36)}
    return exif


def encode(img, fmt, **options):
    buffer = BytesIO()
    img.save(buffer, format=fmt, **options)
    return buffer.getvalue()


def assert_clean(contents):
    img = Image.open(BytesIO(contents))
    assert img.format == "JPEG"
    assert not img.getexif() and not img.getexif().get_ifd(GPS_IFD)
    assert set(img.info) <= {"jfif", "jfif_version", "jfif_unit", "jfif_density"}
    assert SECRET not in contents


def test_jpeg_metadata_is_removed():
    original = encode(Image.new("RGB", (40, 20), "red"), "JPEG",
                      exif=exif_with_gps(), xmp=XMP, comment=SECRET)
    #the premise: the upload really carries all three
    before = Image.open(BytesIO(original))
    assert before.getexif().get_ifd(GPS_IFD)
    assert before.info["comment"] == SECRET and before.info["xmp"] == XMP
    assert_clean(photos.prepare_photo(original))


def test_png_metadata_is_removed():
    text = PngInfo()
    text.add_text("Comment", SECRET.decode())
    text.add_itxt("XML:com.adobe.xmp", XMP.decode())
    original = encode(Image.new("RGB", (40, 20), "red"), "PNG",
                      pnginfo=text, exif=exif_with_gps())
    assert SECRET in original
    assert_clean(photos.prepare_photo(original))


@pytest.mark.parametrize("fmt", ["WEBP", "GIF"])
def test_other_formats_become_clean_jpegs(fmt):
    options = {"exif": exif_with_gps(), "xmp": XMP} if fmt == "WEBP" else {"comment": SECRET}
    original = encode(Image.new("RGB", (40, 20), "red"), fmt, **options)
    assert SECRET in original
    assert_clean(photos.prepare_photo(original))


def test_photos_are_turned_upright_then_scaled_down():
    exif = Image.Exif()
    exif[0x0112] = 6  #stored sideways
    original = encode(Image.new("RGB", (3200, 1600), "red"), "JPEG", exif=exif)
    assert Image.open(BytesIO(photos.prepare_photo(original))).size == (800, 1600)


@pytest.mark.parametrize("directory", [photos.DATA_DIR, photos.DATA_DIR / "uploads",
                                       photos.DATA_DIR / ".." / "data" / "x"])
def test_photos_are_never_stored_in_the_data_directory(directory):
    with pytest.raises(ValueError):
        photos.LocalPhotoStore(directory)


def test_the_default_directory_is_beside_the_data(monkeypatch):
    monkeypatch.delenv("PHOTO_DIR", raising=False)
    assert photos.get_photo_store().directory == photos.BACKEND_DIR / "uploads"
