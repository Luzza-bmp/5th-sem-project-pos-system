def test_register_normalizes_email_and_blocks_duplicates(client):
    r1 = client.post(
        "/api/v1/auth/register",
        json={"email": "  Owner@Pasaley.NP ", "full_name": "Pujan Shrestha", "password": "StrongPassword123"},
    )
    assert r1.status_code == 201
    data = r1.json()
    assert data["user"]["email"] == "owner@pasaley.np"
    assert data["access_token"]

    r2 = client.post(
        "/api/v1/auth/register",
        json={"email": "owner@pasaley.np", "full_name": "Duplicate User", "password": "StrongPassword123"},
    )
    assert r2.status_code == 409


def test_login_rejects_wrong_credentials_and_accepts_valid(client):
    client.post(
        "/api/v1/auth/register",
        json={"email": "cashier@pasaley.np", "full_name": "Cashier One", "password": "ValidPassword123"},
    )

    bad = client.post(
        "/api/v1/auth/login",
        json={"email": "cashier@pasaley.np", "password": "WrongPassword"},
    )
    assert bad.status_code == 401

    good = client.post(
        "/api/v1/auth/login",
        json={"email": "CASHIER@PASALEY.NP", "password": "ValidPassword123"},
    )
    assert good.status_code == 200
    assert good.json()["user"]["email"] == "cashier@pasaley.np"
