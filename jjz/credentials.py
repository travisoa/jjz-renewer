"""Verify a phone-login business credential and save it atomically.

The new credential is checked against the configured vehicle, or for a first setup
against the account's vehicle list, while it is still in memory. The existing
authorization file is never read or copied.
"""

import re
from urllib.parse import unquote, urlsplit

from .api import ApiClient, ApiError, BUSINESS_LOGIN_PATHS, SERVICE_ORIGINS, authorization_value
from .auth import AuthError
from .config import PLACEHOLDER_PLATE, ConfigError
from .domain import account_vehicles, normalize
from .storage import replace_file


def validate_phone_login_settings(settings, *, require_plate=True):
    settings.validate_service()
    if settings.base_url not in SERVICE_ORIGINS:
        raise ConfigError("手机号登录只支持已核对的官方进京证服务源。")
    if require_plate and settings.plate == PLACEHOLDER_PLATE:
        raise ConfigError("请先在配置中填写本人的真实车牌。")


def callback_ticket(url):
    """Select a protocol only from the official, actual callback landing URL."""
    try:
        if not isinstance(url, str) or any(ord(c) < 32 or ord(c) == 127 for c in url):
            raise ValueError
        parsed = urlsplit(url)
        valid = (parsed.scheme == "https" and parsed.hostname == "jjz.jtgl.beijing.gov.cn"
                 and parsed.port == 2443 and parsed.username is None and parsed.password is None
                 and parsed.path in BUSINESS_LOGIN_PATHS and not parsed.fragment)
        if not valid:
            raise ValueError
        values = {}
        for part in parsed.query.split("&"):
            key, _, value = part.partition("=")
            if re.search(r"%(?![0-9a-fA-F]{2})", key + value):
                raise ValueError
            key, value = unquote(key, errors="strict"), unquote(value, errors="strict")
            values.setdefault(key, []).append(value)
        tokens, states = values.get("token", []), values.get("state", ["101000004071"])
        if len(tokens) != 1 or len(states) != 1 or not tokens[0] or not states[0]:
            raise ValueError
        # Preserve Base64 '+' exactly, matching decodeURIComponent in the H5.
        authorization_value(tokens[0])
    except (TypeError, ValueError, UnicodeError, ApiError):
        raise AuthError("官方回调未返回已知业务登录页和唯一票据，已停止，请核对实际登录流程。") from None
    return parsed.path, tokens[0], states[0]


def verify_phone_authorization(settings, authorization, client_factory=None):
    """Return the state response once it shows the configured vehicle."""
    validate_phone_login_settings(settings)
    # The new credential stays in memory. Do not inspect or temporarily copy
    # the existing authorization file merely to test a new login.
    client = (client_factory or ApiClient)(settings, authorization=authorization)
    response = client.state()
    normalize(response, settings.plate)
    return response


def verify_account_authorization(settings, authorization, client_factory=None):
    """Return the state response once its vehicle list reads cleanly; setup picks the vehicle later."""
    validate_phone_login_settings(settings, require_plate=False)
    client = (client_factory or ApiClient)(settings, authorization=authorization)
    response = client.state()
    account_vehicles(response)
    return response


def save_authorization(settings, authorization):
    """Check the credential's format and atomically save it with mode 0600.

    Callers handle server verification. Manual auth-set only checks the format.
    """
    replace_file(settings.auth_file, authorization_value(authorization).encode("utf-8"))
