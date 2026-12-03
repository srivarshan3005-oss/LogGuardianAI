from app.rate_limit import limiter


def test_login_rate_limit_triggers_429(client):
    limiter.reset()  # ensure independence from any other test's login attempts

    responses = []
    for _ in range(15):
        resp = client.post(
            "/api/auth/login",
            data={"username": "admin", "password": "definitely-wrong-password"},
        )
        responses.append(resp.status_code)

    assert 401 in responses  # normal failed-login behavior still works
    assert 429 in responses  # and it eventually gets rate-limited
    # Once limited, it stays limited for the remaining attempts in this burst.
    first_429 = responses.index(429)
    assert all(code == 429 for code in responses[first_429:])


def test_register_rate_limit_triggers_429(client):
    limiter.reset()

    responses = []
    for i in range(10):
        resp = client.post("/api/auth/register", json={
            "username": f"ratelimit_user_{i}",
            "email": f"ratelimit_user_{i}@example.com",
            "password": "TestPass123",
        })
        responses.append(resp.status_code)

    assert 429 in responses
