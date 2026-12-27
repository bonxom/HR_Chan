from types import SimpleNamespace

from app.core.config import Settings
from app.core.security import client_ip


def _req(xff: str | None, host: str = "172.18.0.5"):
    headers = {"X-Forwarded-For": xff} if xff is not None else {}
    return SimpleNamespace(headers=headers, client=SimpleNamespace(host=host))


def test_client_ip_ignores_spoofed_leftmost_hop_with_one_trusted_proxy() -> None:
    settings = Settings(_env_file=None, trust_forwarded_for=True, trusted_proxy_hops=1)
    req = _req("1.2.3.4, 203.0.113.99")
    assert client_ip(req, settings) == "203.0.113.99"


def test_client_ip_selects_nth_from_right_for_two_trusted_proxies() -> None:
    settings = Settings(_env_file=None, trust_forwarded_for=True, trusted_proxy_hops=2)
    req = _req("1.2.3.4, 198.51.100.7, 10.0.0.12")
    assert client_ip(req, settings) == "198.51.100.7"


def test_client_ip_falls_back_to_socket_host_when_hops_insufficient_or_untrusted() -> None:
    untrusted = Settings(_env_file=None, trust_forwarded_for=False)
    assert client_ip(_req("1.2.3.4", "127.0.0.1"), untrusted) == "127.0.0.1"

    two_hops = Settings(_env_file=None, trust_forwarded_for=True, trusted_proxy_hops=2)
    assert client_ip(_req("198.51.100.7", "172.18.0.5"), two_hops) == "172.18.0.5"
