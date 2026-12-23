import re
from datetime import datetime, timedelta

import pytest

import mailer
import ratelimit
from accounts import umd_address
from conftest import postgres_only
from models import EmailToken, User, UserVerification

pytestmark = postgres_only


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, "send_email",
                        lambda to, subject, body: sent.append((to, body)))
    return sent


def register(client, email="ada@umd.edu"):
    body = client.post("/register",
                       json={"email": email, "password": "correct horse", "name": "Ada"}).json()
    return {"Authorization": f"Bearer {body['access_token']}"}


def send(client, auth):
    return client.post("/verify/request", headers=auth)


def confirm(client, auth, token):
    return client.post("/verify", headers=auth, json={"token": token})


def code_in(mail):
    return re.search(r"\n\n([A-Za-z0-9_-]{40,})$", mail[1]).group(1)


@pytest.mark.parametrize("email, address", [
    ("ada@umd.edu", "ada@umd.edu"),
    ("Ada.L@TerpMail.UMD.edu", "ada.l@terpmail.umd.edu"),
    ("ada+dorm@umd.edu", "ada@umd.edu"),
    ("ada@gmail.com", None),
    ("ada@cs.umd.edu", None),
    ("ada@umd.edu.evil.com", None),
    ("ada@notumd.edu", None),
    ("ada@evil.com@umd.edu", None),
    ("+dorm@umd.edu", None),
    ("ada\nbcc:x@umd.edu", None),
    ("umd.edu", None),
])
def test_umd_addresses(email, address):
    assert umd_address(email) == address


def test_verifying(client, db, outbox):
    auth = register(client, "Ada+dorm@UMD.edu")
    assert send(client, auth).json() == {"verified": False}
    [mail] = outbox
    assert mail[0] == "ada@umd.edu"
    token = code_in(mail)
    assert db.query(EmailToken.token_hash).one()[0] != token  #stored hashed

    assert confirm(client, auth, token).json() == {"verified": True}
    assert db.query(UserVerification.email).one()[0] == "ada@umd.edu"
    assert send(client, auth).json() == {"verified": True}
    assert len(outbox) == 1


def test_a_code_works_once(client, db, outbox):
    auth = register(client)
    send(client, auth)
    token = code_in(outbox[0])
    confirm(client, auth, token)
    db.query(UserVerification).delete()
    db.commit()
    assert confirm(client, auth, token).status_code == 400


def test_an_expired_code_is_refused(client, db, outbox):
    auth = register(client)
    send(client, auth)
    token = db.query(EmailToken).one()
    assert timedelta(hours=23) < token.expires_at - datetime.utcnow() <= timedelta(hours=24)
    token.expires_at = datetime.utcnow() - timedelta(seconds=1)
    db.commit()
    assert confirm(client, auth, code_in(outbox[0])).status_code == 400
    assert db.query(UserVerification).count() == 0


def test_a_new_code_cancels_the_old_one(client, outbox):
    auth = register(client)
    send(client, auth)
    send(client, auth)
    assert confirm(client, auth, code_in(outbox[0])).status_code == 400
    assert confirm(client, auth, code_in(outbox[1])).status_code == 200


def test_a_code_needs_the_account_it_was_made_for(client, outbox):
    ada = register(client)
    other = register(client, "bob@umd.edu")
    send(client, ada)
    token = code_in(outbox[0])
    assert client.post("/verify", json={"token": token}).status_code == 401
    assert confirm(client, other, token).status_code == 400
    assert confirm(client, ada, token).status_code == 200


def test_one_address_verifies_one_account(client, db, outbox):
    first = register(client, "ada@umd.edu")
    second = register(client, "ada+two@umd.edu")
    send(client, first)
    confirm(client, first, code_in(outbox[0]))
    send(client, second)
    assert confirm(client, second, code_in(outbox[1])).status_code == 409
    assert db.query(UserVerification).count() == 1


def test_other_domains_get_no_email(client, outbox):
    assert send(client, register(client, "ada@gmail.com")).status_code == 400
    assert outbox == []


def test_sending_is_limited_per_account(client, outbox, monkeypatch):
    monkeypatch.setattr(ratelimit, "EMAILS_PER_ACCOUNT", (2, 3600))
    auth = register(client)
    assert [send(client, auth).status_code for _ in range(3)] == [200, 200, 429]
    assert len(outbox) == 2


def test_other_spellings_cannot_use_up_the_owners_emails(client, outbox, monkeypatch):
    monkeypatch.setattr(ratelimit, "EMAILS_PER_ADDRESS", (2, 3600))
    others = [register(client, f"ada+{n}@umd.edu") for n in range(3)]
    assert [send(client, auth).status_code for auth in others] == [200, 200, 429]
    assert send(client, register(client, "ada@umd.edu")).status_code == 200
    assert len(outbox) == 3


def test_sending_is_limited_per_client(client, outbox, monkeypatch):
    monkeypatch.setattr(ratelimit, "EMAILS_PER_CLIENT", (2, 3600))
    codes = [send(client, register(client, f"u{n}@umd.edu")).status_code for n in range(3)]
    assert codes == [200, 200, 429]


def test_a_refused_client_uses_up_no_other_quota(client, outbox, monkeypatch):
    monkeypatch.setattr(ratelimit, "EMAILS_PER_CLIENT", (1, 3600))
    monkeypatch.setattr(ratelimit, "EMAILS_PER_ACCOUNT", (1, 3600))
    monkeypatch.setattr(ratelimit, "EMAILS_PER_ADDRESS", (1, 3600))
    send(client, register(client, "bob@umd.edu"))
    auth = register(client, "Ada@umd.edu")
    assert send(client, auth).status_code == 429
    assert send(client, {**auth, "X-Forwarded-For": "203.0.113.9"}).status_code == 200


def test_a_deleted_account_cannot_use_its_token(client, db, outbox):
    auth = register(client)
    db.query(User).delete()
    db.commit()
    assert send(client, auth).status_code == 401


def test_account_says_who_is_logged_in(client, db, outbox):
    auth = register(client)
    assert client.get("/account", headers=auth).json() == {
        "name": "Ada", "email": "ada@umd.edu", "verified": False}
    send(client, auth)
    confirm(client, auth, code_in(outbox[0]))
    assert client.get("/account", headers=auth).json()["verified"] is True


def test_account_needs_a_live_login(client, db):
    assert client.get("/account").status_code in (401, 403)
    bad = {"Authorization": "Bearer not-a-token"}
    assert client.get("/account", headers=bad).status_code == 401
    auth = register(client)
    assert client.delete("/account", headers=auth).status_code == 204
    assert client.get("/account", headers=auth).status_code == 401
