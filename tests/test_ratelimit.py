import pytest
from fastapi import HTTPException

import ratelimit

ACCOUNT = {"email": "a@umd.edu", "password": "correct horse", "name": "Ada"}


def login(client, password="wrong", ip=None):
    headers = {"X-Forwarded-For": ip} if ip else {}
    return client.post("/login", headers=headers,
                       json={"email": ACCOUNT["email"], "password": password})


@pytest.fixture(autouse=True)
def three_failures(monkeypatch):
    monkeypatch.setattr(ratelimit, "LOGIN_FAILURES", (3, 900))


def test_failed_logins_are_limited(client):
    client.post("/register", json=ACCOUNT)
    assert [login(client).status_code for _ in range(3)] == [401] * 3
    response = login(client, ACCOUNT["password"])
    assert response.status_code == 429
    assert 0 < int(response.headers["Retry-After"]) <= 900


def test_successful_logins_do_not_count(client):
    client.post("/register", json=ACCOUNT)
    login(client)
    login(client)
    assert [login(client, ACCOUNT["password"]).status_code for _ in range(5)] == [200] * 5
    assert login(client).status_code == 401
    assert login(client).status_code == 429


def test_the_last_forwarded_address_is_the_client(client):
    for n in range(3):
        login(client, ip=f"10.0.0.{n}, 203.0.113.5")
    #earlier entries are whatever the client sent, so changing them does not help
    assert login(client, ip="10.9.9.9, 203.0.113.5").status_code == 429
    assert login(client, ip="203.0.113.6").status_code == 401


def test_the_limit_ends_with_the_window(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(ratelimit.time, "monotonic", lambda: now[0])
    ratelimit.take("k", (1, 60))
    with pytest.raises(HTTPException):
        ratelimit.take("k", (1, 60))
    now[0] += 60
    ratelimit.take("k", (1, 60))


def test_old_keys_are_evicted(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(ratelimit.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(ratelimit, "MAX_KEYS", 3)
    for key in "abc":
        ratelimit.take(key, (1, 60))
    now[0] += 61
    ratelimit.take("d", (1, 60))
    assert set(ratelimit._hits) == {"d"}
    for key in "efg":  #none expired: the oldest goes
        ratelimit.take(key, (1, 60))
    assert set(ratelimit._hits) == {"e", "f", "g"}


def test_a_limit_of_zero_is_off():
    for _ in range(100):
        ratelimit.take("k", (0, 60))
