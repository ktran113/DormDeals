"""Checks and decodes uploaded images, for /search and listing photos."""

from io import BytesIO

import anyio
from fastapi import HTTPException
from PIL import Image, ImageOps, UnidentifiedImageError

#48 MP phone photos (8064x6048) fit under both limits
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_IMAGE_PIXELS = 60_000_000
#Pillow only tries these parsers, so a file cannot reach any of its many others.
#The JPEG one also reads the multi-picture (MPO) photos some phones save.
ACCEPTED_FORMATS = ("JPEG", "PNG", "WEBP", "GIF")
#larger images are scaled down. A 12 MP phone photo (4032x3024) is left as is,
#and the encoder resizes everything to 224x224 anyway.
MAX_WORKING_EDGE = 4096
#a 60 MP image needs hundreds of MB while it is decoded, so one at a time
decode_limiter = anyio.CapacityLimiter(1)

def decode_upload(contents):
    """Turn uploaded bytes into an upright RGB image, or raise a 4xx."""
    if not contents:
        raise HTTPException(400, "The file is empty.")
    if len(contents) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            413, f"The file is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")

    wrong_type = "Upload a JPEG, PNG, WEBP or GIF image."
    too_many_pixels = f"The image is over {MAX_IMAGE_PIXELS // 1_000_000} megapixels."
    try:
        #open() only reads the header, so size and format are known before decoding
        img = Image.open(BytesIO(contents), formats=ACCEPTED_FORMATS)
        width, height = img.size
        if width * height > MAX_IMAGE_PIXELS:
            raise HTTPException(413, too_many_pixels)
        #shrink before rotating and converting, which each copy the whole image
        if max(img.size) > MAX_WORKING_EDGE:
            if img.mode in ("1", "P"):
                img = img.convert("RGB")  #these would otherwise resize without smoothing
            img.thumbnail((MAX_WORKING_EDGE, MAX_WORKING_EDGE))
        #phones store photos sideways and record the rotation in EXIF
        return ImageOps.exif_transpose(img).convert("RGB")
    except HTTPException:
        raise
    except Image.DecompressionBombError:
        raise HTTPException(413, too_many_pixels)
    except UnidentifiedImageError:
        raise HTTPException(400, wrong_type)
    except Exception:
        #Pillow raises several unrelated types on damaged files
        raise HTTPException(400, "The image is damaged and could not be read.")
