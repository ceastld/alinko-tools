"""Submit the current day's step total to a Zepp Life account."""

from __future__ import annotations

import datetime as dt
import json
import re
import time
from base64 import b64encode
from dataclasses import dataclass
from urllib.parse import parse_qs, quote, urlsplit
from uuid import uuid4

import httpx

__all__ = ["StepSubmission", "ZeppError", "ZeppSubmissionUnconfirmed", "submit_steps"]

_APP = "com.xiaomi.hm.health"
_VERSION = "6.12.0"
_SHANGHAI = dt.timezone(dt.timedelta(hours=8), "Asia/Shanghai")
_MAINLAND_MOBILE = re.compile(r"1[0-9]{10}")
_MINUTES_PER_DAY = 1440
_INITIAL_SYNC_TIME = 1597306380


class ZeppError(Exception):
    """Zepp could not log in or accept the submission."""


class ZeppSubmissionUnconfirmed(ZeppError):
    """The request may have succeeded. Check Zepp Life before retrying."""


@dataclass(frozen=True, slots=True)
class StepSubmission:
    """The date in Beijing time and the step total confirmed by Zepp."""

    date: dt.date
    steps: int


def _json_object(response: httpx.Response) -> dict:
    try:
        payload = response.json()
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


async def _login(client: httpx.AsyncClient, account: str, password: str) -> tuple[str, str]:
    phone = account.removeprefix("+86")
    is_phone = _MAINLAND_MOBILE.fullmatch(phone) is not None
    login_name = f"+86{phone}" if is_phone else account
    first = await client.post(
        f"https://api-user.zepp.com/registrations/{quote(login_name, safe='')}/tokens",
        data={
            "client_id": "HuaMi",
            "country_code": "CN",
            "json_response": "true",
            "name": login_name,
            "password": password,
            "redirect_uri": "https://s3-us-west-2.amazonaws.com/hm-registration/successsignin.html",
            "state": "REDIRECTION",
            "token": "access",
        },
    )
    if first.status_code == 429:
        raise ZeppError("Zepp 登录请求过于频繁，请稍后再试。")
    if first.is_error:
        raise ZeppError(f"Zepp 登录失败（HTTP {first.status_code}）。")

    access = _json_object(first).get("access")
    if not access and first.is_redirect:
        location = first.headers.get("Location", "")
        try:
            access = parse_qs(urlsplit(location).query).get("access", [None])[0]
        except ValueError:
            pass
    if not isinstance(access, str) or not access:
        raise ZeppError("Zepp 登录响应缺少访问凭据。")

    second = await client.post(
        "https://account.zepp.com/v2/client/login",
        data={
            "app_name": _APP,
            "country_code": "CN",
            "code": access,
            "device_id": str(uuid4()),
            "device_model": "android_phone",
            "app_version": _VERSION,
            "grant_type": "access_token",
            "allow_registration": "false",
            "dn": (
                "account.zepp.com,api-user.zepp.com,api-mifit.zepp.com,"
                "api-watch.zepp.com,app-analytics.zepp.com,api-analytics.huami.com,auth.zepp.com"
            ),
            "source": _APP,
            "third_name": "huami_phone" if is_phone else "huami",
        },
    )
    if not second.is_success:
        raise ZeppError(f"Zepp 会话建立失败（HTTP {second.status_code}）。")

    token_info = _json_object(second).get("token_info")
    if isinstance(token_info, dict):
        user_id = token_info.get("user_id")
        token = token_info.get("app_token")
        if type(user_id) in (str, int) and user_id and isinstance(token, str) and token:
            return str(user_id), token
    raise ZeppError("Zepp 会话响应缺少用户 ID 或令牌。")


def _band_data(day: dt.date, steps: int, device_id: str) -> str:
    # Generate the empty minute records required by the band-data format.
    summary = {
        "v": 6,
        "slp": {
            "st": 0, "ed": 0, "dp": 0, "lt": 0, "wk": 0,
            "usrSt": -1440, "usrEd": -1440, "wc": 0, "is": 0,
            "lb": 0, "to": 0, "dt": 0, "rhr": 0, "ss": 0,
        },
        "stp": {
            "ttl": steps, "dis": 0, "cal": 0, "wk": 0, "rn": 0,
            "runDist": 0, "runCal": 0, "stage": [],
        },
        "goal": 0,
        "tz": "28800",
    }
    record = {
        "data_hr": b64encode(b"\xfe" * _MINUTES_PER_DAY).decode("ascii"),
        "date": day.isoformat(),
        "data": [{
            "start": 0,
            "stop": _MINUTES_PER_DAY - 1,
            "value": b64encode(bytes(3 * _MINUTES_PER_DAY)).decode("ascii"),
            "tz": 32,
            "did": device_id,
            "src": 24,
        }],
        "summary": json.dumps(summary, separators=(",", ":")),
        "source": 24,
        "type": 0,
    }
    return json.dumps([record], separators=(",", ":"))


async def submit_steps(account: str, password: str, steps: int) -> StepSubmission:
    """Overwrite today's step total in Zepp Life using the supplied account.

    Accepts an email address or a mainland Chinese mobile number and a step
    total from 1 through 98,800. Raises ValueError for invalid inputs or
    ZeppError for a rejected or unconfirmed request.
    """
    if not isinstance(account, str) or not 1 <= len(account.strip()) <= 128:
        raise ValueError("Zepp 账号长度必须为 1 到 128 个字符。")
    if not isinstance(password, str) or not 1 <= len(password) <= 128:
        raise ValueError("Zepp 密码长度必须为 1 到 128 个字符。")
    if type(steps) is not int or not 1 <= steps <= 98_800:
        raise ValueError("步数必须是 1 到 98,800 之间的整数。")

    headers = {"User-Agent": f"MiFit/{_VERSION} (MCE16; Android 16; Density/1.5)", "app_name": _APP}
    async with httpx.AsyncClient(headers=headers, timeout=30.0, follow_redirects=False) as client:
        try:
            user_id, token = await _login(client, account.strip(), password)
        except httpx.RequestError:
            raise ZeppError("无法连接 Zepp 登录服务。") from None

        now = dt.datetime.now(_SHANGHAI)
        device_id = uuid4().hex[:16].upper()
        try:
            response = await client.post(
                "https://api-mifit-cn.huami.com/v1/data/band_data.json",
                params={"t": time.time_ns() // 1_000_000},
                data={
                    "userid": user_id,
                    "last_sync_data_time": _INITIAL_SYNC_TIME,
                    "device_type": 0,
                    "last_deviceid": device_id,
                    "data_json": _band_data(now.date(), steps, device_id),
                },
                headers={"apptoken": token},
            )
        except httpx.RequestError:
            raise ZeppSubmissionUnconfirmed("未收到成功确认，请在 Zepp Life 核对当天步数。") from None

    message = _json_object(response).get("message")
    if response.is_success and isinstance(message, str) and message.lower() == "success":
        return StepSubmission(date=now.date(), steps=steps)
    if response.is_client_error or (response.is_success and isinstance(message, str) and message):
        raise ZeppError(f"Zepp 拒绝了步数提交（HTTP {response.status_code}）。")
    raise ZeppSubmissionUnconfirmed("未收到成功确认，请在 Zepp Life 核对当天步数。")
