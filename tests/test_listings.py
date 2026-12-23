from datetime import datetime
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image
from starlette.requests import Request

import jobs
import listings
import photos
import uploads
from auth import create_access_token
from conftest import postgres_only
from models import Job, Listing, ListingImage, User, UserVerification

pytestmark = postgres_only


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("PHOTO_DIR", str(tmp_path / "photos"))
    return tmp_path / "photos"


@pytest.fixture
def account(db):
    """Make a user and return the headers that log them in."""
    def make(name, verified=True):
        user = User(email=f"{name}@umd.edu", password="x", name=name.title())
        db.add(user)
        db.flush()
        if verified:
            db.add(UserVerification(user_id=user.id, email=user.email))
        db.commit()
        return {"Authorization": f"Bearer {create_access_token({'sub': str(user.id)})}"}
    return make


@pytest.fixture
def ada(account):
    return account("ada")


@pytest.fixture
def bob(account):
    return account("bob")


def picture(color="red"):
    buffer = BytesIO()
    Image.new("RGB", (32, 32), color).save(buffer, format="PNG")
    return buffer.getvalue()


FIELDS = {"title": "Desk lamp", "description": "Works", "price_cents": 1500,
          "condition": "good", "area": "north_campus"}


def post(client, auth, pictures=1, **changes):
    files = [("photos", (f"{n}.png", picture(), "image/png")) for n in range(pictures)]
    return client.post("/listings", headers=auth, data={**FIELDS, **changes}, files=files)


def test_create_and_read(client, db, ada, store):
    response = post(client, ada, pictures=4)
    assert response.status_code == 201, response.text
    body = response.json()
    assert {k: body[k] for k in FIELDS} == FIELDS
    assert (body["status"], body["hidden"], body["is_owner"]) == ("active", False, True)
    assert body["photos"] == [f"/listings/{body['id']}/photos/{n}" for n in range(4)]
    assert len(list(store.iterdir())) == 4

    seen = client.get(f"/listings/{body['id']}").json()
    assert seen["title"] == "Desk lamp" and seen["is_owner"] is False
    photo = client.get(seen["photos"][3])
    assert photo.headers["content-type"] == "image/jpeg"
    assert Image.open(BytesIO(photo.content)).format == "JPEG"


def test_uploaded_photos_have_no_gps_data(client, ada):
    exif = Image.Exif()
    exif[0x8825] = {1: "N", 2: (38.0, 59.0, 12.0)}
    buffer = BytesIO()
    Image.new("RGB", (32, 32)).save(buffer, format="JPEG", exif=exif, comment=b"at home",
                                    xmp=b"<x:xmpmeta>at home</x:xmpmeta>")
    listing = client.post("/listings", headers=ada, data=FIELDS,
                          files={"photos": ("a.jpg", buffer.getvalue(), "image/jpeg")}).json()
    served = client.get(listing["photos"][0]).content
    img = Image.open(BytesIO(served))
    assert not img.getexif().get_ifd(0x8825) and b"at home" not in served


def test_a_title_containing_script_is_harmless(client, ada):
    title = '<script>alert("x")</script>'
    listing_id = post(client, ada, title=title).json()["id"]
    response = client.get(f"/listings/{listing_id}")
    assert response.headers["content-type"] == "application/json"
    assert response.json()["title"] == title


@pytest.mark.parametrize("auth, status", [(None, 401), ("unverified", 403)])
def test_posting_needs_a_verified_account(client, db, account, store, auth, status):
    headers = account("eve", verified=False) if auth else {}
    assert post(client, headers).status_code == status
    assert db.query(Listing).count() == 0 and not store.exists()


@pytest.mark.parametrize("changes", [
    {"title": "   "}, {"title": "x" * 101}, {"title": "a\x00b"},
    {"description": "x" * 2001}, {"price_cents": -1}, {"price_cents": 1_000_001},
    {"price_cents": "12.50"}, {"condition": "broken"}, {"area": "1 Main St"},
])
def test_bad_fields(client, db, ada, changes):
    assert post(client, ada, **changes).status_code == 422
    assert db.query(Listing).count() == 0


@pytest.mark.parametrize("pictures, status", [(0, 422), (5, 400)])
def test_one_to_four_photos(client, db, ada, store, pictures, status):
    assert post(client, ada, pictures=pictures).status_code == status
    assert db.query(Listing).count() == 0 and not store.exists()


def test_one_bad_photo_rejects_the_whole_listing(client, db, ada, store):
    files = [("photos", ("a.png", picture(), "image/png")),
             ("photos", ("b.png", b"not an image", "image/png"))]
    response = client.post("/listings", headers=ada, data=FIELDS, files=files)
    assert response.status_code == 400
    assert db.query(Listing).count() == 0 and not store.exists()


def test_photo_uploads_have_the_search_limits(client, ada, monkeypatch):
    monkeypatch.setattr(uploads, "MAX_IMAGE_PIXELS", 100)
    assert post(client, ada).status_code == 413


def test_a_failed_save_leaves_no_files(client, db, ada, store, monkeypatch):
    real = photos.LocalPhotoStore.save
    saved = []

    def fail_second(self, contents):
        if saved:
            raise OSError("disk full")
        saved.append(real(self, contents))
        return saved[0]

    monkeypatch.setattr(photos.LocalPhotoStore, "save", fail_second)
    with pytest.raises(OSError):
        post(client, ada, pictures=2)
    assert saved and list(store.iterdir()) == [] and db.query(Listing).count() == 0


def test_the_owner_can_edit_and_sell(client, ada):
    listing_id = post(client, ada).json()["id"]
    response = client.patch(f"/listings/{listing_id}", headers=ada,
                            json={"title": "Lamp", "price_cents": 0, "area": "other"})
    assert response.status_code == 200
    assert (response.json()["title"], response.json()["price_cents"]) == ("Lamp", 0)
    assert response.json()["description"] == "Works"
    changed = client.patch(f"/listings/{listing_id}", headers=ada, json={"condition": "fair"})
    assert changed.json()["condition"] == "fair"

    for _ in range(2):  #marking twice is harmless
        response = client.post(f"/listings/{listing_id}/sold", headers=ada)
        assert response.json()["status"] == "sold"


@pytest.mark.parametrize("changes", [
    {"title": None}, {"title": " "}, {"price_cents": -5}, {"status": "active"},
    {"hidden": False}, {"owner_id": 2}, {"condition": "broken"}, {"condition": None},
])
def test_bad_edits(client, ada, changes):
    listing_id = post(client, ada).json()["id"]
    assert client.patch(f"/listings/{listing_id}", headers=ada,
                        json=changes).status_code == 422


def test_user_a_cannot_edit_user_b_listing(client, db, ada, bob, store):
    listing_id = post(client, ada).json()["id"]
    url = f"/listings/{listing_id}"
    assert client.patch(url, headers=bob, json={"title": "Mine"}).status_code == 403
    assert client.post(url + "/sold", headers=bob).status_code == 403
    assert client.delete(url, headers=bob).status_code == 403
    assert client.delete(url).status_code == 401
    listing = db.get(Listing, listing_id)
    assert (listing.title, listing.status) == ("Desk lamp", "active")
    assert len(list(store.iterdir())) == 1


def test_deleting_removes_rows_and_files(client, db, ada, store):
    listing = post(client, ada, pictures=2).json()
    url = f"/listings/{listing['id']}"
    assert client.delete(url, headers=ada).status_code == 204
    assert client.get(url).status_code == 404
    assert client.get(listing["photos"][0]).status_code == 404
    assert db.query(ListingImage).count() == 0 and list(store.iterdir()) == []


def test_a_hidden_listing_looks_absent_to_others(client, db, ada, bob):
    listing = post(client, ada).json()
    url = f"/listings/{listing['id']}"
    db.get(Listing, listing["id"]).hidden = True
    db.commit()
    for headers in ({}, bob):
        assert client.get(url, headers=headers).status_code == 404
        assert client.get(listing["photos"][0], headers=headers).status_code == 404
        assert client.get("/listings", headers=headers).json()["items"] == []
    assert client.patch(url, headers=bob, json={"title": "x"}).status_code == 404
    assert client.get(url, headers=ada).json()["hidden"] is True
    assert client.get(listing["photos"][0], headers=ada).status_code == 200


def test_contact_details_only_for_verified_users(client, account, ada, bob):
    listing_id = post(client, ada).json()["id"]
    url = f"/listings/{listing_id}"
    assert client.get(url, headers=bob).json()["contact"] == {"name": "Ada",
                                                             "email": "ada@umd.edu"}
    bad = {"Authorization": "Bearer not-a-token"}
    for headers in ({}, bad, account("eve", verified=False)):
        for response in (client.get(url, headers=headers),
                         client.get("/listings", headers=headers)):
            assert response.status_code == 200
            assert "ada@umd.edu" not in response.text and "Ada" not in response.text


def listed(client, **params):
    response = client.get("/listings", params=params)
    assert response.status_code == 200, response.text
    return [item["title"] for item in response.json()["items"]]


def test_filters(client, db, ada):
    post(client, ada, title="cheap", price_cents=100, area="off_campus", condition="fair")
    post(client, ada, title="dear", price_cents=900)
    sold = post(client, ada, title="sold").json()["id"]
    client.post(f"/listings/{sold}/sold", headers=ada)

    assert listed(client) == ["dear", "cheap"]  #newest first, sold left out
    assert listed(client, area="off_campus") == ["cheap"]
    assert listed(client, condition="good") == ["dear"]
    assert listed(client, min_price_cents=101) == ["dear"]
    assert listed(client, max_price_cents=100) == ["cheap"]
    mine = client.get("/listings", headers=ada, params={"mine": True}).json()["items"]
    assert [i["title"] for i in mine] == ["sold", "dear", "cheap"]
    assert client.get("/listings", params={"mine": True}).status_code == 401


def test_pages_follow_the_cursor_through_equal_times(client, db, ada):
    for n in range(5):
        post(client, ada, title=f"item {n}")
    #the same moment for all, so only the id can order them
    db.query(Listing).update({Listing.created_at: datetime(2026, 1, 1)})
    db.commit()

    first = client.get("/listings", params={"limit": 2}).json()
    post(client, ada, title="posted while paging")
    seen, page = [i["title"] for i in first["items"]], first
    while page["next_cursor"]:
        page = client.get("/listings",
                          params={"limit": 2, "cursor": page["next_cursor"]}).json()
        seen += [i["title"] for i in page["items"]]
    assert seen == [f"item {n}" for n in range(4, -1, -1)]


def test_page_size_and_cursor_are_checked(client):
    assert client.get("/listings", params={"limit": 51}).status_code == 422
    assert client.get("/listings", params={"limit": 0}).status_code == 422
    assert client.get("/listings", params={"cursor": "nonsense"}).status_code == 400
    assert client.get(f"/listings/{2**40}").status_code == 422


def test_listing_routes_come_before_the_static_files(client):
    assert client.get("/listings").json() == {"items": [], "next_cursor": None}
    assert client.get("/dashboard.html").status_code == 200


def test_a_failure_after_the_commit_keeps_the_photos(client, db, ada, store, monkeypatch):
    def fail(*args):
        raise RuntimeError("lost the connection")

    monkeypatch.setattr(listings, "to_out", fail)
    with pytest.raises(RuntimeError):
        post(client, ada)
    assert db.query(Listing).count() == 1 and len(list(store.iterdir())) == 1


def test_a_half_written_photo_is_removed(client, db, ada, store, monkeypatch):
    def half(path, contents):
        path.touch()
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_bytes", half)
    with pytest.raises(OSError):
        post(client, ada)
    assert list(store.iterdir()) == [] and db.query(Listing).count() == 0


@pytest.mark.parametrize("who, status", [(None, 401), ("eve", 403)])
def test_the_upload_is_not_read_until_the_caller_may_post(client, account, monkeypatch,
                                                          who, status):
    def read(*args, **kwargs):
        raise AssertionError("the upload was read")

    headers = account(who, verified=False) if who else {}
    monkeypatch.setattr(Request, "form", read)
    assert post(client, headers).status_code == status


def test_an_unverified_owner_cannot_change_a_listing(client, db, ada):
    listing_id = post(client, ada).json()["id"]
    db.query(UserVerification).delete()
    db.commit()
    url = f"/listings/{listing_id}"
    assert client.patch(url, headers=ada, json={"title": "x"}).status_code == 403
    assert client.post(url + "/sold", headers=ada).status_code == 403
    assert client.delete(url, headers=ada).status_code == 403
    listing = db.get(Listing, listing_id)
    assert (listing.title, listing.status) == ("Desk lamp", "active")


def test_times_say_they_are_utc(client, ada):
    body = post(client, ada).json()
    for name in ("created_at", "updated_at"):
        assert datetime.fromisoformat(body[name]).utcoffset().total_seconds() == 0


def test_creating_a_listing_queues_its_job_in_the_same_transaction(client, db, ada,
                                                                   store, monkeypatch):
    listing = post(client, ada).json()
    assert listing["search_state"] == "processing"
    assert [(j.kind, j.listing_id, j.status) for j in db.query(Job)] \
        == [("embed_listing", listing["id"], "queued")]

    def fail(db, listing_id):
        raise RuntimeError("no queue")

    monkeypatch.setattr(jobs, "add_embed_job", fail)
    with pytest.raises(RuntimeError):
        post(client, ada)
    assert db.query(Listing).count() == 1 and len(list(store.iterdir())) == 1


def test_only_the_owner_sees_the_search_state(client, db, ada, bob):
    url = f"/listings/{post(client, ada).json()['id']}"
    db.query(Job).update({Job.status: "failed", Job.last_error: "secret path"})
    db.commit()
    mine = client.get(url, headers=ada)
    assert mine.json()["search_state"] == "failed" and "secret path" not in mine.text
    assert client.get(url, headers=bob).json()["search_state"] is None
