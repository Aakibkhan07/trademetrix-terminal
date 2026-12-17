"""The CSRF cookie only names a Domain the browser is actually on (app.trademetrix.co, Dec 17)."""

from types import SimpleNamespace
from unittest.mock import patch

from middleware.csrf import cookie_domain_for


def _req(**headers):
    return SimpleNamespace(headers=headers)


def test_no_configured_domain_is_host_only():
    with patch("middleware.csrf.settings.cookie_domain", ""):
        assert cookie_domain_for(_req(host="app.trademetrix.co")) is None


def test_matching_forwarded_host_keeps_domain():
    with patch("middleware.csrf.settings.cookie_domain", "trademetrix-demo.onrender.com"):
        req = _req(host="trademetrix-api.onrender.com", **{"x-forwarded-host": "trademetrix-demo.onrender.com"})
        assert cookie_domain_for(req) == "trademetrix-demo.onrender.com"


def test_other_host_drops_domain_so_the_browser_keeps_the_cookie():
    with patch("middleware.csrf.settings.cookie_domain", "trademetrix-demo.onrender.com"):
        req = _req(host="trademetrix-api.onrender.com", **{"x-forwarded-host": "app.trademetrix.co"})
        assert cookie_domain_for(req) is None


def test_parent_domain_covers_subdomains():
    with patch("middleware.csrf.settings.cookie_domain", ".trademetrix.co"):
        assert cookie_domain_for(_req(host="app.trademetrix.co:443")) == ".trademetrix.co"
