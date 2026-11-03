"""Tests for NOVA Desktop Companion — allowlist enforcement, RPC authorization, and CLI."""

from __future__ import annotations

import json
import logging
import warnings
from unittest.mock import MagicMock, patch
import pytest

from companion import __main__ as companion_main
from companion.__main__ import (
    __version__,
    _is_safe_url,
    _open_app,
    _open_site,
    _search_web,
    handle_rpc,
    is_app_allowed,
    is_site_allowed,
)


def _run_coro(coro):
    """Run an async coroutine without event loop teardown conflicts."""
    try:
        coro.send(None)
    except StopIteration as exc:
        return exc.value
    raise RuntimeError("Coroutine did not finish on first tick")


def test_companion_version():
    assert __version__ == "0.1.0"


def test_allowlist_apps():
    assert is_app_allowed("notepad") is True
    assert is_app_allowed("calculator") is True
    assert is_app_allowed("vscode") is True
    assert is_app_allowed("powershell") is False
    assert is_app_allowed("cmd.exe") is False
    assert is_app_allowed("bash") is False


def test_allowlist_sites():
    assert is_site_allowed("youtube.com") is True
    assert is_site_allowed("google.com") is True
    # Sites requiring confirmation (non-allowlisted)
    assert is_site_allowed("github.com") is False
    assert is_site_allowed("attacker.com") is False
    assert is_site_allowed("evil.corp") is False


def test_safe_url_validation():
    # Allowlisted HTTPS
    assert _is_safe_url("https://www.youtube.com") is True
    assert _is_safe_url("https://google.com/search?q=test") is True

    # Insecure HTTP rejected
    assert _is_safe_url("http://www.youtube.com") is False

    # Blocked schemes rejected
    assert _is_safe_url("file:///C:/Windows/System32/cmd.exe") is False
    assert _is_safe_url("javascript:alert(1)") is False
    assert _is_safe_url("data:text/html,<h1>Hello</h1>") is False

    # Non-allowlisted host rejected
    assert _is_safe_url("https://sketchy-site.org") is False


@patch("companion.__main__.platform.system", return_value="Windows")
@patch("companion.__main__.subprocess.Popen")
def test_open_app_allowed(mock_popen, mock_platform):
    res = _open_app("notepad")
    assert res["ok"] is True
    assert "Notepad" in res["message"]
    mock_popen.assert_called_once_with("notepad", shell=True)


def test_open_app_denied():
    res = _open_app("format_c")
    assert res["ok"] is False
    assert res["code"] == "rejected_by_companion"


@patch("companion.__main__.webbrowser.open")
def test_open_site_allowed(mock_webbrowser):
    res = _open_site("https://www.youtube.com")
    assert res["ok"] is True
    assert res["code"] == "success"
    mock_webbrowser.assert_called_once_with("https://www.youtube.com")


def test_open_site_denied():
    res = _open_site("https://untrusted-site.com")
    assert res["ok"] is False
    assert res["code"] == "rejected_by_companion"


def test_rpc_unauthorized_caller():
    data = MagicMock()
    data.caller_identity = "regular_user_123"
    data.payload = json.dumps({"action": "open_app", "app": "notepad"})

    res_str = _run_coro(handle_rpc(data))
    res = json.loads(res_str)
    assert res["ok"] is False
    assert res["code"] == "rejected_by_companion"
    assert "agent role required" in res["message"]


@patch("companion.__main__.platform.system", return_value="Windows")
@patch("companion.__main__.subprocess.Popen")
def test_rpc_authorized_agent_caller(mock_popen, mock_platform):
    data = MagicMock()
    data.caller_identity = "nova-voice-agent"
    data.payload = json.dumps({"action": "open_app", "app": "notepad"})

    res_str = _run_coro(handle_rpc(data))
    res = json.loads(res_str)
    assert res["ok"] is True
    assert res["code"] == "success"
    mock_popen.assert_called_once_with("notepad", shell=True)


def test_cli_version_flag(capsys):
    with pytest.raises(SystemExit) as exc:
        with patch("sys.argv", ["jarvis-companion", "--version"]):
            companion_main.main()
    assert exc.value.code == 0
    captured = capsys.readouterr()
    assert "jarvis-companion 0.1.0" in captured.out or "jarvis-companion 0.1.0" in captured.err


def test_cli_log_level_flag():
    """--log-level sets log level; token supplied via env var (safe path, no --token)."""
    with patch("sys.argv", ["jarvis-companion", "--log-level", "DEBUG", "--url", "wss://fake"]):
        with patch.dict("os.environ", {"JARVIS_COMPANION_TOKEN": "fake-token-from-env"}):
            with patch("companion.__main__.run_companion") as mock_run:
                mock_run.return_value = None
                with patch("asyncio.run"):
                    companion_main.main()
                    assert logging.getLogger("nova.companion").level == logging.DEBUG


def test_cli_token_flag_emits_deprecation_warning():
    """--token on CLI is deprecated and MUST emit a DeprecationWarning (security)."""
    with patch("sys.argv", ["jarvis-companion", "--url", "wss://fake", "--token", "my-secret-jwt"]):
        with patch("companion.__main__.run_companion"):
            with patch("asyncio.run"):
                with warnings.catch_warnings(record=True) as w:
                    warnings.simplefilter("always")
                    companion_main.main()
                dep_warnings = [x for x in w if issubclass(x.category, DeprecationWarning)]
                assert len(dep_warnings) >= 1, (
                    "Expected DeprecationWarning when --token flag is used on CLI"
                )


def test_env_var_token_no_deprecation_warning():
    """JARVIS_COMPANION_TOKEN env var path must NOT trigger a DeprecationWarning."""
    with patch("sys.argv", ["jarvis-companion", "--url", "wss://fake"]):
        with patch.dict("os.environ", {"JARVIS_COMPANION_TOKEN": "safe-env-token"}):
            with patch("companion.__main__.run_companion"):
                with patch("asyncio.run"):
                    with warnings.catch_warnings(record=True) as w:
                        warnings.simplefilter("always")
                        companion_main.main()
                    dep_warnings = [x for x in w if issubclass(x.category, DeprecationWarning)]
                    assert len(dep_warnings) == 0, (
                        "No DeprecationWarning should be raised when using JARVIS_COMPANION_TOKEN env var"
                    )
