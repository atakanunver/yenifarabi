"""Tarayıcı tanıma (tarama.py): 404 yağmuru uyarı üretir, normal trafik üretmez."""

import logging

import pytest

import auth
import tarama


@pytest.fixture(autouse=True)
def _temiz():
    tarama._sayac.clear()
    yield
    tarama._sayac.clear()


def test_esik_asilinca_bir_kez_uyarir(caplog):
    caplog.set_level(logging.WARNING, logger="uvicorn.error")
    sonuc = [tarama.kaydet("1.2.3.4", 404, simdi=float(i) / 10) for i in range(tarama.ESIK + 10)]
    assert sonuc.count(True) == 1 and sonuc[tarama.ESIK - 1] is True
    assert sum("tarama ip=1.2.3.4" in r.message for r in caplog.records) == 1


def test_normal_trafik_ve_diger_durumlar_uyarmaz():
    assert not any(tarama.kaydet("1.2.3.4", 200, simdi=float(i)) for i in range(100))
    assert not any(tarama.kaydet("", 404, simdi=float(i)) for i in range(100))
    assert not any(tarama.kaydet("5.6.7.8", 404, simdi=float(i) * 10) for i in range(100))  # pencere dışına yayılmış


def test_ipler_ayri_sayilir():
    assert not any(tarama.kaydet(f"9.9.9.{i}", 404, simdi=0.0) for i in range(tarama.ESIK * 2))


def test_uygulama_404_yagmurunda_loglar(caplog):
    from fastapi.testclient import TestClient

    from app import app

    caplog.set_level(logging.WARNING, logger="uvicorn.error")
    with TestClient(app) as c:
        for i in range(tarama.ESIK):
            assert c.get(f"/.env-{i}").status_code == 404
    assert any("tarama ip=" in r.message for r in caplog.records)


def test_basarisiz_giris_ip_anahtarini_loglar_kullanici_adini_degil(conn, caplog):
    caplog.set_level(logging.WARNING, logger="uvicorn.error")
    for _ in range(auth.DENEME_ESIK):
        auth.hata_kaydet(conn, "u:gizlisifre123")
        auth.hata_kaydet(conn, "ip:8.8.8.8")
    msgs = [r.message for r in caplog.records if "giris_hata" in r.message]
    assert len(msgs) == auth.DENEME_ESIK and msgs[-1].endswith("ENGEL")
    assert all("gizlisifre123" not in m for m in msgs)
