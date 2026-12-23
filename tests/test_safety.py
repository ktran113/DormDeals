from io import BytesIO

import pytest
from PIL import Image

import jobs
import main
import photos
import ratelimit
import worker
from auth import create_access_token
from conftest import pad, postgres_only
from models import (EmailToken, Job, Listing, ListingImage, Product, Report, User,
                    UserVerification)

pytestmark = postgres_only


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("PHOTO_DIR", str(tmp_path / "photos"))
    return tmp_path / "photos"


@pytest.fixture(autouse=True)
def catalog(db, use_index):
    db.add(Product(id=1, asin="a1", title="catalog lamp"))
    db.commit()
    use_index([[1, 0]], [1], [1, 0])


@pytest.fixture
def account(db):
    def make(name, verified=True, email=None):
        user = User(email=email or f"{name}@umd.edu", password="x", name=name.title())
        db.add(user)
        db.flush()
        if verified:
            db.add(UserVerification(user_id=user.id, email=f"{name}@umd.edu"))
        db.commit()
        return {"Authorization": f"Bearer {create_access_token({'sub': str(user.id)})}"}
    return make


@pytest.fixture
def ada(account):
    return account("ada")


@pytest.fixture
def bob(account):
    return account("bob")


def picture():
    buffer = BytesIO()
    Image.new("RGB", (16, 16), "red").save(buffer, format="PNG")
    return buffer.getvalue()


def post(client, auth, title="Lamp"):
    response = client.post(
        "/listings", headers=auth, files={"photos": ("a.png", picture(), "image/png")},
        data={"title": title, "price_cents": 500, "condition": "good", "area": "other"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def embed(x=1.0):
    """Run the worker on whatever is queued."""
    worker.run(lambda img: pad([x, 0]), photos.get_photo_store(), drain=True)


def search(client, **params):
    response = client.post("/search", params=params,
                           files={"file": ("q.png", picture(), "image/png")})
    assert response.status_code == 200, response.text
    return response.json()


def for_sale(client, **params):
    return [x["title"] for x in search(client, grouped=True, **params)["listings"]]


def test_a_new_listing_appears_in_search_without_a_restart(client, ada):
    listing_id = post(client, ada)
    assert for_sale(client) == []  #not embedded yet
    embed()
    body = search(client, grouped=True)
    [found] = body["listings"]
    assert found == {"id": listing_id, "title": "Lamp", "price_cents": 500,
                     "condition": "good", "area": "other",
                     "photo": f"/listings/{listing_id}/photos/0", "score": 1.0}
    assert [x["title"] for x in body["catalog"]] == ["catalog lamp"]
    assert client.get(found["photo"]).status_code == 200


def test_listings_are_ranked_and_limited(client, ada):
    for title, x in [("near", 0.5), ("nearest", 0.9), ("far", 0.1)]:
        post(client, ada, title)
        embed(x)
    assert for_sale(client) == ["nearest", "near", "far"]
    assert for_sale(client, k=1) == ["nearest"]


def test_search_is_a_bare_catalog_list_unless_grouped(client, ada):
    post(client, ada)
    embed()
    assert [x["title"] for x in search(client)] == ["catalog lamp"]


def test_grouped_search_with_listings_off(client, monkeypatch):
    monkeypatch.setattr(main, "LISTINGS_ENABLED", False)
    body = search(client, grouped=True)
    assert body["listings"] == [] and len(body["catalog"]) == 1


def test_a_sold_item_leaves_search(client, ada):
    listing_id = post(client, ada)
    embed()
    assert for_sale(client) == ["Lamp"]
    client.post(f"/listings/{listing_id}/sold", headers=ada)
    assert for_sale(client) == []


def test_hidden_and_deleted_items_leave_search(client, ada, account, monkeypatch):
    monkeypatch.setenv("ADMIN_EMAILS", "root@umd.edu")
    root = account("root")
    listing_id = post(client, ada)
    embed()
    client.post(f"/admin/listings/{listing_id}/hide", headers=root)
    assert for_sale(client) == []
    client.post(f"/admin/listings/{listing_id}/unhide", headers=root)
    assert for_sale(client) == ["Lamp"]
    client.delete(f"/listings/{listing_id}", headers=ada)
    assert for_sale(client) == []


def report(client, auth, listing_id, reason="spam"):
    return client.post(f"/listings/{listing_id}/report", headers=auth, json={"reason": reason})


def test_reporting_once_per_user(client, db, ada, bob, account):
    listing_id = post(client, ada)
    assert report(client, {}, listing_id).status_code == 401
    assert report(client, account("eve", verified=False), listing_id).status_code == 403
    assert report(client, ada, listing_id).status_code == 400
    assert report(client, bob, listing_id, "  ").status_code == 422
    assert report(client, bob, listing_id, "x" * 501).status_code == 422
    assert report(client, bob, listing_id).status_code == 204
    assert report(client, bob, listing_id, "again").status_code == 409
    assert report(client, bob, 999).status_code == 404
    assert db.query(Report).count() == 1


def test_an_admin_sees_reports_and_hides(client, ada, bob, account, monkeypatch):
    monkeypatch.setenv("ADMIN_EMAILS", "other@umd.edu, Root@UMD.edu")
    root = account("root")
    listing_id = post(client, ada)
    report(client, bob, listing_id)
    [row] = client.get("/admin/reports", headers=root).json()
    assert (row["listing_id"], row["title"], row["reason"], row["hidden"]) \
        == (listing_id, "Lamp", "spam", False)
    assert client.post(f"/admin/listings/{listing_id}/hide", headers=root).status_code == 204
    assert client.get(f"/listings/{listing_id}", headers=bob).status_code == 404
    assert client.get("/admin/reports", headers=root).json()[0]["hidden"] is True
    assert client.post("/admin/listings/999/hide", headers=root).status_code == 404


def test_only_a_verified_admin_address_is_an_admin(client, db, account, ada, monkeypatch):
    listing_id = post(client, ada)
    db.get(Listing, listing_id).hidden = True
    db.commit()
    monkeypatch.setenv("ADMIN_EMAILS", "root@umd.edu")
    #registered with the admin's address but never proved it
    claimed = account("mallory", verified=False, email="root@umd.edu")
    #verified as someone else, whatever it registered with
    renamed = account("eve", email="Root@umd.edu")
    for headers, status in [({}, 401), (ada, 403), (claimed, 403), (renamed, 403)]:
        assert client.get("/admin/reports", headers=headers).status_code == status
        for action in ("hide", "unhide"):
            url = f"/admin/listings/{listing_id}/{action}"
            assert client.post(url, headers=headers).status_code == status
    db.expire_all()
    assert db.get(Listing, listing_id).hidden is True
    monkeypatch.delenv("ADMIN_EMAILS")
    assert client.get("/admin/reports", headers=ada).status_code == 403


def test_deleting_an_account_removes_its_listings_and_photos(client, db, ada, bob, store):
    mine = post(client, ada)
    post(client, ada, "Chair")
    kept = post(client, bob, "Desk")
    report(client, bob, mine)
    report(client, ada, kept)
    db.add(EmailToken(user_id=1, token_hash="h", email="ada@umd.edu",
                      expires_at=db.get(Listing, mine).created_at))
    db.commit()

    assert client.delete("/account", headers=ada).status_code == 204
    assert [x.id for x in db.query(Listing)] == [kept]
    assert db.query(ListingImage).count() == 1 and len(list(store.iterdir())) == 1
    assert [j.listing_id for j in db.query(Job)] == [kept]
    assert db.query(Report).count() == 0 and db.query(EmailToken).count() == 0
    assert [u.name for u in db.query(User)] == ["Bob"]
    assert db.query(UserVerification).count() == 1
    #the old token no longer works
    assert client.delete("/account", headers=ada).status_code == 401
    assert client.get("/listings", headers=ada, params={"mine": True}).status_code == 401
    assert jobs.failed_listings(db, [mine]) == set()


def test_posting_is_limited_per_account(client, ada, bob, monkeypatch):
    monkeypatch.setattr(ratelimit, "POSTS", (2, 3600))
    post(client, ada)
    post(client, ada)
    response = client.post("/listings", headers=ada,
                           files={"photos": ("a.png", picture(), "image/png")})
    assert response.status_code == 429
    post(client, bob)


def test_search_is_limited_per_client(client, monkeypatch):
    monkeypatch.setattr(ratelimit, "SEARCHES", (2, 60))
    files = {"file": ("q.png", picture(), "image/png")}
    assert [client.post("/search", files=files).status_code for _ in range(3)] \
        == [200, 200, 429]
    assert client.post("/search", files=files,
                       headers={"X-Forwarded-For": "203.0.113.7"}).status_code == 200
