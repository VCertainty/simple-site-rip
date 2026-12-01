"""Expired or missing logins are reported in plain words, with what to do."""
import pytest

from ssr import logparse


@pytest.mark.parametrize("line,expect", [
    ("[example][warning] cookies: example.com/session expired at 2026-11-30 10:00:00", "Your login for example.com has expired"),
    ("ERROR: [youtube] abc: Sign in to confirm you’re not a bot. Use --cookies-from-browser", "proof you're not a bot"),
    ("ERROR: [youtube] abc: Sign in to confirm your age. This video may be inappropriate", "age-restricted"),
    ("[example][error] AuthenticationError: Invalid login credentials", "turned down the saved login"),
    ("[example][error] AuthRequired: 'cookies' needed to access this resource", "needs you to be logged in"),
    ("[example][error] HttpError: '403 Forbidden' (Cloudflare challenge)", "checking your browser"),
])
def test_login_problems_become_plain_sentences(line, expect):
    assert expect in logparse._login_problem("some output\n" + line + "\n")
    assert "Import cookies" in logparse._login_problem(line)        # always says what to do


def test_ordinary_errors_are_not_called_login_problems():
    log = "[example][error] HttpError: '404 Not Found' for 'https://example.com/x'\nnot a warning: login required\n"
    assert logparse._login_problem(log) == ""                     # only error/warning lines count


def test_login_expiring_soon():
    msg = logparse._login_expiring("[example][warning] cookies: example.com/sid will expire in less than 5 hours")
    assert "example.com expires within 5 hour" in msg
    assert logparse._login_expiring("nothing here") == ""
