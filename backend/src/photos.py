"""
Listing photos: re-encoded without metadata, and kept on local disk.

Local disk only is a stand-in until an object store is chosen: a container's
disk is emptied on restart. See deploy/LISTINGS.md.
"""

import os
import uuid
from io import BytesIO
from pathlib import Path

import uploads

BACKEND_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BACKEND_DIR / "data"
MAX_EDGE = 1600


def prepare_photo(contents):
    """An upload as JPEG bytes carrying nothing but the pixels, or a 4xx."""
    img = uploads.decode_upload(contents)  #already turned upright
    img.thumbnail((MAX_EDGE, MAX_EDGE))
    #phone photos record GPS positions in EXIF and XMP, and Pillow copies some
    #of img.info (such as comments) into the file it writes
    img.info.clear()
    buffer = BytesIO()
    img.save(buffer, format="JPEG", quality=85)
    return buffer.getvalue()


class LocalPhotoStore:
    def __init__(self, directory):
        self.directory = Path(directory).resolve()
        if self.directory == DATA_DIR or DATA_DIR in self.directory.parents:
            raise ValueError("PHOTO_DIR must be outside backend/data/")

    def save(self, contents):
        self.directory.mkdir(parents=True, exist_ok=True)
        key = f"{uuid.uuid4().hex}.jpg"  #never taken from the upload's file name
        try:
            (self.directory / key).write_bytes(contents)
        except BaseException:
            self.delete(key)  #a full disk can leave half a file
            raise
        return key

    def path(self, key):
        return self.directory / key

    def delete(self, key):
        self.path(key).unlink(missing_ok=True)


def get_photo_store():
    return LocalPhotoStore(os.getenv("PHOTO_DIR") or BACKEND_DIR / "uploads")
