import asyncio
import json
from functools import partial
from urllib.parse import parse_qs

import httpx
import pytest

from alinko_tools import zepp


def use_transport(monkeypatch, handler):
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(zepp.httpx, "AsyncClient", partial(httpx.AsyncClient, transport=transport))


@pytest.mark.parametrize("account", ["13800000000", "+8613800000000", "user@example.test"])
def test_submit_steps(monkeypatch, account):
    requests = []
    phone = "@" not in account

    def respond(request):
        requests.append(request)
        form = parse_qs(request.content.decode())
        if request.url.host == "api-user.zepp.com":
            assert form["name"] == (["+8613800000000"] if phone else [account])
            assert form["password"] == ["example-password"]
            return httpx.Response(200, json={"access": "example-access"})
        if request.url.host == "account.zepp.com":
            assert form["code"] == ["example-access"]
            assert form["third_name"] == (["huami_phone"] if phone else ["huami"])
            return httpx.Response(200, json={"token_info": {"user_id": 42, "app_token": "example-token"}})

        assert request.url.host == "api-mifit-cn.huami.com"
        assert request.url.path == "/v1/data/band_data.json"
        assert request.headers["apptoken"] == "example-token"
        assert form["userid"] == ["42"]
        record, = json.loads(form["data_json"][0])
        assert json.loads(record["summary"])["stp"]["ttl"] == 1234
        assert record["data"][0]["did"] == form["last_deviceid"][0]
        return httpx.Response(200, json={"message": "success"})

    use_transport(monkeypatch, respond)
    result = asyncio.run(zepp.submit_steps(account, "example-password", 1234))

    assert result.steps == 1234
    assert len(requests) == 3
    form = parse_qs(requests[-1].content.decode())
    assert json.loads(form["data_json"][0])[0]["date"] == result.date.isoformat()


@pytest.mark.parametrize("steps", [0, -1, True, 98_801, 1.0, "5"])
def test_rejects_invalid_steps(monkeypatch, steps):
    def unexpected_request(request):
        pytest.fail(f"Invalid input triggered a request to {request.url.host}")

    use_transport(monkeypatch, unexpected_request)
    with pytest.raises(ValueError):
        asyncio.run(zepp.submit_steps("user@example.test", "example-password", steps))


def test_reports_unknown_result_without_retrying(monkeypatch):
    requests = []

    def respond(request):
        requests.append(request)
        if request.url.host == "api-user.zepp.com":
            return httpx.Response(302, headers={"Location": "https://example.test/?access=example-access"})
        if request.url.host == "account.zepp.com":
            return httpx.Response(200, json={"token_info": {"user_id": 42, "app_token": "example-token"}})
        raise httpx.ReadTimeout("request could have been processed", request=request)

    use_transport(monkeypatch, respond)
    with pytest.raises(zepp.ZeppSubmissionUnconfirmed):
        asyncio.run(zepp.submit_steps("user@example.test", "example-password", 1))
    assert [request.url.host for request in requests] == [
        "api-user.zepp.com", "account.zepp.com", "api-mifit-cn.huami.com",
    ]
