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
