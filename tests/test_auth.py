import base64
import json
import time
from datetime import timedelta

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from jose import jwt

from auth import create_access_token, get_current_user_id
from models import User

ACCOUNT = {"email": "a@umd.edu", "password": "correct horse", "name": "Ada"}

#no real endpoint requires login yet, so the dependency is tested on its own app
protected = FastAPI()


@protected.get("/me")
def me(user_id: int = Depends(get_current_user_id)):
    return {"user_id": user_id}


def get_me(token):
    return TestClient(protected).get("/me", headers={"Authorization": f"Bearer {token}"})


def test_register_returns_a_working_token(client, db):
    response = client.post("/register", json=ACCOUNT)
    assert response.status_code == 200
    body = response.json()
    assert (body["email"], body["name"]) == (ACCOUNT["email"], ACCOUNT["name"])
    assert get_me(body["access_token"]).json() == {"user_id": body["user_id"]}
    assert db.get(User, body["user_id"]).password != ACCOUNT["password"]


def test_duplicate_email(client, db):
    client.post("/register", json=ACCOUNT)
    response = client.post("/register", json={**ACCOUNT, "name": "Someone else"})
    assert response.status_code == 400
    assert db.query(User).count() == 1


def test_login(client):
    user_id = client.post("/register", json=ACCOUNT).json()["user_id"]
    response = client.post("/login", json={"email": ACCOUNT["email"],
                                           "password": ACCOUNT["password"]})
    assert response.status_code == 200
    assert get_me(response.json()["access_token"]).json() == {"user_id": user_id}


@pytest.mark.parametrize("email, password", [
    (ACCOUNT["email"], "wrong password"),
    ("nobody@umd.edu", ACCOUNT["password"]),
])
def test_bad_login(client, email, password):
    client.post("/register", json=ACCOUNT)
    response = client.post("/login", json={"email": email, "password": password})
    assert response.status_code == 401
    assert "access_token" not in response.json()


def test_expired_token():
    token = create_access_token({"sub": "1"}, expires_delta=timedelta(seconds=-1))
    assert get_me(token).status_code == 401


def test_tampered_payload():
    header, payload, signature = create_access_token({"sub": "1"}).split(".")
    claims = json.loads(base64.urlsafe_b64decode(payload + "=="))
    claims["sub"] = "2"
    forged = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    assert get_me(f"{header}.{forged}.{signature}").status_code == 401


def test_token_signed_with_another_secret():
    token = jwt.encode({"sub": "1"}, "a-different-secret", algorithm="HS256")
    assert get_me(token).status_code == 401


def test_missing_token():
    assert TestClient(protected).get("/me").status_code == 401


def test_login_token_expires_in_30_days():
    claims = jwt.get_unverified_claims(create_access_token({"sub": "1"}))
    thirty_days = 30 * 24 * 60 * 60
    assert claims["exp"] - time.time() == pytest.approx(thirty_days, abs=60)
