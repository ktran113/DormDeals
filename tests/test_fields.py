import pytest

ACCOUNT = {"email": "a@umd.edu", "password": "correct horse", "name": "Ada"}


@pytest.mark.parametrize("bad", ["a\\u0000b", "a\\ud800b"])
@pytest.mark.parametrize("path, field", [
    ("/register", "name"), ("/register", "email"), ("/register", "password"),
    ("/login", "email"), ("/login", "password"),
])
def test_text_that_cannot_be_stored_is_refused(client, path, field, bad):
    body = {**ACCOUNT, field: "PLACEHOLDER"}
    fields = ", ".join(f'"{k}": "{v}"' for k, v in body.items())
    response = client.post(path, content="{%s}" % fields.replace("PLACEHOLDER", bad),
                           headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", field]


@pytest.mark.parametrize("content_type", ["application/json", "text/plain",
                                          "application/octet-stream", None])
def test_a_body_that_is_not_utf_8(client, content_type):
    response = client.post("/login", content=b'{"email": "\xff"}',
                           headers={"Content-Type": content_type} if content_type else {})
    assert response.status_code in (400, 422)
