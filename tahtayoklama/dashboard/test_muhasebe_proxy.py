"""muhasebe_proxy.py birim testleri (unittest)."""

import asyncio
import unittest
from unittest.mock import patch

import muhasebe_proxy
from starlette.requests import Request


def _istek(yol: str = "/muhasebe", metod: str = "GET", sorgu: str = "") -> Request:
    scope = {
        "type": "http",
        "method": metod,
        "path": yol,
        "query_string": sorgu.encode(),
        "headers": [(b"host", b"farabi.local"), (b"cookie", b"oturum=gecerli")],
    }

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    return Request(scope, receive)


class _SahteConn:
    def close(self):
        pass


class TestMuhasebeProxy(unittest.TestCase):
    def test_oturumsuz_sayfa_girise_yonlendirir(self):
        with patch("muhasebe_proxy.db.baglanti", return_value=_SahteConn()), patch(
            "muhasebe_proxy.auth.dogrula", return_value=False
        ):
            yanit = asyncio.run(muhasebe_proxy.muhasebe_kok(_istek("/muhasebe")))
        self.assertEqual(yanit.status_code, 303)
        self.assertEqual(yanit.headers["location"], "/giris")

    def test_oturumsuz_api_401_doner(self):
        with patch("muhasebe_proxy.db.baglanti", return_value=_SahteConn()), patch(
            "muhasebe_proxy.auth.dogrula", return_value=False
        ):
            yanit = asyncio.run(
                muhasebe_proxy.muhasebe_alt(_istek("/muhasebe/api/firmalar"), "api/firmalar")
            )
        self.assertEqual(yanit.status_code, 401)

    def test_oturumlu_istek_baslikla_iletilir(self):
        yakalanan = {}

        def sahte_ilet(hedef, metod, yol, basliklar, govde):
            yakalanan.update(hedef=hedef, metod=metod, yol=yol, basliklar=basliklar)
            return 200, [("Content-Type", "text/html; charset=utf-8")], b"<h1>Muhasebe</h1>"

        with patch("muhasebe_proxy.db.baglanti", return_value=_SahteConn()), patch(
            "muhasebe_proxy.auth.dogrula", return_value=True
        ), patch(
            "muhasebe_proxy._ayar_oku", return_value=("http://127.0.0.1:8070", "test-gizli")
        ), patch("muhasebe_proxy._senkron_ilet", side_effect=sahte_ilet):
            yanit = asyncio.run(
                muhasebe_proxy.muhasebe_alt(_istek("/muhasebe/alim/5", sorgu="firma_sec=2"), "alim/5")
            )
        self.assertEqual(yanit.status_code, 200)
        self.assertEqual(yakalanan["yol"], "/alim/5?firma_sec=2")
        self.assertEqual(yakalanan["basliklar"]["X-Forwarded-Prefix"], "/muhasebe")
        self.assertEqual(yakalanan["basliklar"]["X-Farabi-Muhasebe-Proxy"], "test-gizli")

    def test_servis_kapaliysa_503(self):
        with patch("muhasebe_proxy.db.baglanti", return_value=_SahteConn()), patch(
            "muhasebe_proxy.auth.dogrula", return_value=True
        ), patch(
            "muhasebe_proxy._ayar_oku", return_value=("http://127.0.0.1:8070", "")
        ), patch("muhasebe_proxy._senkron_ilet", side_effect=ConnectionRefusedError("kapali")):
            yanit = asyncio.run(muhasebe_proxy.muhasebe_kok(_istek("/muhasebe")))
        self.assertEqual(yanit.status_code, 503)


if __name__ == "__main__":
    unittest.main()
