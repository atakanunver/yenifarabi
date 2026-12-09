"""
ses/nova_oturum.py — NOVA oturumu (Gemini `session` karşılığı), sahte WS sunucusuyla, ağsız.

Doğrulanan: el sıkışma + yapilandir sırası, şema dönüşümü, VAD → segment, metin turu,
görselde istisna, sunucu olaylarının Gemini benzeri mesajlara çevrilmesi,
araç çağrısı ↔ arac_sonuc turu.
"""

import asyncio
import json
import struct
import sys
import uuid
from pathlib import Path

import numpy as np
import pytest
import websockets

KOK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK))

from core.nova_ayar import NovaAyar, yukle           # noqa: E402
from ses.nova_oturum import NovaHatasi, NovaOturum, araclari_hazirla, sema_openai  # noqa: E402

BILDIRIM = [{
    "name": "pdf_sayfa", "description": "Kitap sayfası",
    "parameters": {"type": "OBJECT", "properties": {"sayfa": {"type": "INTEGER"}, "ders": {"type": "STRING"}},
                   "required": ["sayfa"]},
}]


def _nva1(pcm: bytes, sira: int = 0) -> bytes:
    return b"NVA1" + uuid.uuid4().bytes + struct.pack("<I", sira) + pcm


def _cerceve(genlik: int) -> bytes:
    """20 ms (320 örnek) sabit genlikli ses."""
    return (np.full(320, genlik, dtype=np.int16)).tobytes()


class SahteSunucu:
    def __init__(self, betik=None):
        self.alinan: list = []
        self.betik = betik  # async def betik(ws, mesaj) → sunucunun tepkisi
        self.sunucu = None
        self.baglantilar: list = []

    async def yayinla(self, olay: dict):
        for ws in list(self.baglantilar):
            await ws.send(json.dumps(olay))

    async def _isle(self, ws):
        self.baglantilar.append(ws)
        async for ham in ws:
            if isinstance(ham, bytes):
                self.alinan.append(("bayt", len(ham)))
                continue
            m = json.loads(ham)
            self.alinan.append(("json", m))
            if m["tur"] == "merhaba":
                await ws.send(json.dumps({"tur": "merhaba_yanit", "oturum_anahtari": "x", "gecerlilik_sn": 900}))
            elif m["tur"] == "oturum_baslat":
                await ws.send(json.dumps({"tur": "oturum_durum", "durum": "AKTIF"}))
            elif self.betik:
                await self.betik(ws, m)

    async def __aenter__(self):
        self.sunucu = await websockets.serve(self._isle, "127.0.0.1", 0)
        self.url = f"ws://127.0.0.1:{self.sunucu.sockets[0].getsockname()[1]}/ws"
        return self

    async def __aexit__(self, *a):
        self.sunucu.close()
        await self.sunucu.wait_closed()

    def jsonlar(self, tur):
        return [m for t, m in self.alinan if t == "json" and m["tur"] == tur]


def _ayar(url):
    return NovaAyar(url=url, tahta_id="fenlab", anahtar="k", ca=None, soz_kesme="hoparlor")


def test_sema_openai_kucuk_harf():
    s = sema_openai(BILDIRIM[0]["parameters"])
    assert s["type"] == "object" and s["properties"]["sayfa"]["type"] == "integer"
    assert s["required"] == ["sayfa"]
    assert BILDIRIM[0]["parameters"]["type"] == "OBJECT"  # girdi değişmez
    assert araclari_hazirla(BILDIRIM)[0]["parameters"]["type"] == "object"


def test_el_sikisma_ve_yapilandirma():
    async def t():
        async with SahteSunucu() as sv:
            async with NovaOturum(_ayar(sv.url), "SİSTEM İSTEMİ", BILDIRIM):
                pass
            turler = [m["tur"] for _, m in sv.alinan if _ == "json"]
            assert turler == ["merhaba", "yapilandir", "oturum_baslat"]
            y = sv.jsonlar("yapilandir")[0]
            assert y["sistem_istemi"] == "SİSTEM İSTEMİ" and y["serbest"] is True
            assert y["araclar"][0]["parameters"]["type"] == "object"
            assert sv.jsonlar("merhaba")[0]["tahta_id"] == "fenlab"
    asyncio.run(t())


def test_baglanti_kurulamazsa_nova_hatasi():
    async def t():
        with pytest.raises(NovaHatasi):
            async with NovaOturum(_ayar("ws://127.0.0.1:9/ws"), "s", []):
                pass
    asyncio.run(t())


def test_vad_segmenti_konusma_bitti_ile_kapanir():
    async def t():
        async with SahteSunucu() as sv:
            async with NovaOturum(_ayar(sv.url), "s", []) as o:
                for _ in range(60):   # 1.2 sn sessiz taban
                    await o.send_realtime_input(media={"data": _cerceve(5), "mime_type": "audio/pcm"})
                for _ in range(40):   # 0.8 sn yüksek sesli konuşma
                    await o.send_realtime_input(media={"data": _cerceve(8000), "mime_type": "audio/pcm"})
                for _ in range(40):   # 0.8 sn sessizlik → bitiş (500 ms)
                    await o.send_realtime_input(media={"data": _cerceve(5), "mime_type": "audio/pcm"})
                await asyncio.sleep(0.1)
            b = sv.jsonlar("konusma_basladi")
            e = sv.jsonlar("konusma_bitti")
            assert len(b) == 1 and len(e) == 1 and b[0]["segment_id"] == e[0]["segment_id"]
            sira = [t if t == "bayt" else m["tur"] for t, m in
                    [(t, m if t == "json" else None) for t, m in sv.alinan]]
            assert sira.index("konusma_basladi") < sira.index("bayt") < sira.index("konusma_bitti")
            assert sum(n for t, n in sv.alinan if t == "bayt") >= 40 * 640  # konuşma sesi gitti
    asyncio.run(t())


def test_mikrofon_kopunca_acik_segment_kapanir(monkeypatch):
    async def t():
        async with SahteSunucu() as sv:
            async with NovaOturum(_ayar(sv.url), "s", []) as o:
                for _ in range(60):
                    await o.send_realtime_input(media={"data": _cerceve(5), "mime_type": "audio/pcm"})
                for _ in range(20):
                    await o.send_realtime_input(media={"data": _cerceve(8000), "mime_type": "audio/pcm"})
                assert len(sv.jsonlar("konusma_bitti")) == 0
                await asyncio.sleep(0.9)       # Farabi konuştu: mikrofon paketleri gelmedi
                await o.send_realtime_input(media={"data": _cerceve(5), "mime_type": "audio/pcm"})
                await asyncio.sleep(0.1)
            assert len(sv.jsonlar("konusma_bitti")) == 1
    asyncio.run(t())


def test_metin_turu_ve_gorsel_gonderimi():
    async def bitir(ws, m):  # her metin turuna yanıt biter → sıradaki bekleyen tur gider
        if m["tur"] == "metin_girdi":
            await ws.send(json.dumps({"tur": "yanit_bitti", "istek_id": "x", "durum": "tamam", "olcum": {}}))

    async def t():
        async with SahteSunucu(bitir) as sv:
            async with NovaOturum(_ayar(sv.url), "s", []) as o:
                await o.send_client_content(turns={"parts": [{"text": "[DERS_ACILISI] merhaba"}]}, turn_complete=True)
                await o.send_client_content(turns={"role": "user", "parts": [{"text": "a"}, {"text": "b"}]})
                await o.send_client_content(turns={"role": "user", "parts": [
                    {"text": "[EKRAN] oku"}, {"inline_data": {"mime_type": "image/jpeg", "data": b"\xff\xd8abc"}}]})
                await o.send_client_content(turns={"parts": [{"inline_data": {"mime_type": "image/jpeg", "data": b"x"}}]})  # metinsiz: gitmez
                await asyncio.sleep(0.4)
            m = sv.jsonlar("metin_girdi")
            assert [x["metin"] for x in m] == ["[DERS_ACILISI] merhaba", "a\nb", "[EKRAN] oku"]
            assert "gorsel" not in m[0]
            import base64
            assert base64.b64decode(m[2]["gorsel"]) == b"\xff\xd8abc" and m[2]["gorsel_mime"] == "image/jpeg"
    asyncio.run(t())


async def _taban_ogret(o, n=60):
    for _ in range(n):
        await o.send_realtime_input(media={"data": _cerceve(5), "mime_type": "audio/pcm"})


def _bayrakli(genlik):
    return {"data": _cerceve(genlik), "mime_type": "audio/pcm", "farabi_konusuyor": True}


def test_soz_kesme_istegi_iptal_eder_ve_konusmayi_yeni_segment_yapar():
    async def betik(ws, m):
        if m["tur"] == "metin_girdi":
            await ws.send(json.dumps({"tur": "yanit_basladi", "istek_id": "ist-1", "segment_id": 0, "seviye": 2, "ornekleme_hz": 24000}))
            await ws.send(_nva1(b"\x01\x02" * 480))

    async def t():
        async with SahteSunucu(betik) as sv:
            async with NovaOturum(_ayar(sv.url), "s", []) as o:
                await _taban_ogret(o)
                await o.send_client_content(turns={"parts": [{"text": "anlat"}]})
                async for r in o.receive():       # Farabi konuşmaya başladı
                    if r.data:
                        break
                for _ in range(8):                # 160 ms: eşik (200 ms) altında → kesme yok
                    await o.send_realtime_input(media=_bayrakli(8000))
                assert sv.jsonlar("iptal") == []
                for _ in range(8):
                    await o.send_realtime_input(media=_bayrakli(8000))
                await asyncio.sleep(0.1)
                assert sv.jsonlar("iptal") == [{"tur": "iptal", "istek_id": "ist-1", "neden": "barge_in"}]
                assert len(sv.jsonlar("konusma_basladi")) == 1
                kesik = [r async for r in _bos_al(o)]
                assert any(r.server_content and r.server_content.interrupted for r in kesik)
                # Öğrenci konuşmaya devam eder, sonra susar → segment kapanır (bayraksız paketler)
                for _ in range(10):
                    await o.send_realtime_input(media={"data": _cerceve(8000), "mime_type": "audio/pcm"})
                for _ in range(40):
                    await o.send_realtime_input(media={"data": _cerceve(5), "mime_type": "audio/pcm"})
                await asyncio.sleep(0.1)
                assert len(sv.jsonlar("konusma_bitti")) == 1
            # İptal edilen isteğin geç gelen sesi atılır
    asyncio.run(t())


async def _bos_al(o):
    while not o._kuyruk.empty():
        yield o._kuyruk.get_nowait()


def test_yanki_soz_kesme_sayilmaz():
    async def betik(ws, m):
        if m["tur"] == "metin_girdi":
            await ws.send(json.dumps({"tur": "yanit_basladi", "istek_id": "ist-1", "segment_id": 0, "seviye": 2, "ornekleme_hz": 24000}))

    async def t():
        async with SahteSunucu(betik) as sv:
            async with NovaOturum(_ayar(sv.url), "s", []) as o:
                await _taban_ogret(o)
                await o.send_client_content(turns={"parts": [{"text": "anlat"}]})
                await asyncio.sleep(0.1)
                for _ in range(80):   # hoparlör yüksek çalıyor, mikrofon yalnız zayıf yankı duyuyor (~-15 dB)
                    o.oynatilan_ses((np.full(480, 8000, dtype=np.int16)).tobytes())
                    await o.send_realtime_input(media=_bayrakli(1400))
                assert sv.jsonlar("iptal") == [] and sv.jsonlar("konusma_basladi") == []
    asyncio.run(t())


def test_soz_kesme_kapaliysa_konusurken_mikrofon_atilir():
    async def t():
        async with SahteSunucu() as sv:
            ayar = NovaAyar(url=sv.url, tahta_id="fenlab", anahtar="k", ca=None, soz_kesme="kapali")
            async with NovaOturum(ayar, "s", []) as o:
                await _taban_ogret(o)
                for _ in range(40):
                    await o.send_realtime_input(media=_bayrakli(8000))
                assert sv.jsonlar("konusma_basladi") == [] and sv.jsonlar("iptal") == []
    asyncio.run(t())


def test_soz_kesme_ayari_yukle(tmp_path):
    cfg = tmp_path / "a.json"
    for ham, beklenen in (("kulaklik", "kulaklik"), ("hoparlor", "hoparlor"), ("KAPALI", "kapali"), ("saçma", "kapali"), (None, "kapali")):
        nova = {"tahta_id": "t", "anahtar": "k"}
        if ham is not None:
            nova["soz_kesme"] = ham
        cfg.write_text(json.dumps({"nova": nova}))
        assert yukle(cfg).soz_kesme == beklenen


def test_sunucu_olaylari_gemini_benzeri_mesaja_cevrilir_ve_arac_dongusu():
    async def betik(ws, m):
        if m["tur"] == "metin_girdi":
            await ws.send(json.dumps({"tur": "altyazi", "metin": "sayfa aç", "kesin": True, "dil": "tr"}))
            await ws.send(json.dumps({"tur": "yanit_metin", "istek_id": "i", "metin": "Açıyorum."}))
            await ws.send(_nva1(b"\x01\x02" * 480))
            await ws.send(json.dumps({"tur": "arac_cagir", "istek_id": "i", "arac": "pdf_sayfa",
                                      "parametreler": {"sayfa": 45}, "onay_gerekli": False, "cagri_id": "c1"}))
        elif m["tur"] == "arac_sonuc":
            await ws.send(json.dumps({"tur": "yanit_bitti", "istek_id": "i", "durum": "tamam", "olcum": {}}))

    async def t():
        async with SahteSunucu(betik) as sv:
            async with NovaOturum(_ayar(sv.url), "s", BILDIRIM) as o:
                await o.send_client_content(turns={"parts": [{"text": "x"}]})
                gelen = []
                async for r in o.receive():
                    gelen.append(r)
                    if r.tool_call:
                        fc = r.tool_call.function_calls[0]
                        assert (fc.id, fc.name, fc.args) == ("c1", "pdf_sayfa", {"sayfa": 45})
                        from types import SimpleNamespace
                        await o.send_tool_response(function_responses=[
                            SimpleNamespace(id="c1", name="pdf_sayfa", response={"result": "45. sayfa gösterildi"})])
                    if r.server_content and r.server_content.turn_complete:
                        break
                assert gelen[0].server_content.input_transcription.text == "sayfa aç"
                assert gelen[1].server_content.output_transcription.text == "Açıyorum."
                assert gelen[2].data == b"\x01\x02" * 480
                assert gelen[-1].server_content.turn_complete is True and gelen[-1].server_content.interrupted is False
            assert sv.jsonlar("arac_sonuc") == [{"tur": "arac_sonuc", "cagri_id": "c1", "sonuc": "45. sayfa gösterildi"}]
    asyncio.run(t())


def test_baglanti_kapanirsa_receive_istisna_firlatir():
    async def betik(ws, m):
        if m["tur"] == "metin_girdi":
            await ws.close()

    async def t():
        async with SahteSunucu(betik) as sv:
            async with NovaOturum(_ayar(sv.url), "s", []) as o:
                await o.send_client_content(turns={"parts": [{"text": "x"}]})
                with pytest.raises(NovaHatasi):
                    async for _ in o.receive():
                        pass
    asyncio.run(t())


def test_nova_ayar_yukle(tmp_path):
    ca = tmp_path / "ca.crt"
    ca.write_text("x")
    cfg = tmp_path / "api_keys.json"
    assert yukle(cfg) is None
    cfg.write_text(json.dumps({"nova": {"tahta_id": "t", "anahtar": ""}}))
    assert yukle(cfg) is None
    cfg.write_text(json.dumps({"nova": {"tahta_id": "t", "anahtar": "k", "ca": str(ca)}}))
    a = yukle(cfg)
    assert a.tahta_id == "t" and a.ca == ca and a.url.startswith("wss://")
    assert "k" not in repr(a.url)


def test_yeni_ders_bayragi_yapilandirmaya_gider():
    async def t():
        async with SahteSunucu() as sv:
            async with NovaOturum(_ayar(sv.url), "s", [], yeni_ders=True):
                pass
            async with NovaOturum(_ayar(sv.url), "s", []):
                pass
            y = sv.jsonlar("yapilandir")
            assert [x["yeni_ders"] for x in y] == [True, False]
    asyncio.run(t())


def test_yanit_surerken_metin_turu_bekletilir_ve_yanit_bitince_sirayla_gider():
    """Gemini kuyruğa alırdı; NOVA yeni isteği eskisini iptal ederek açar → istemci sıraya koymalı."""
    async def betik(ws, m):
        if m["tur"] == "metin_girdi" and m["metin"] == "ilk":
            await ws.send(json.dumps({"tur": "yanit_basladi", "istek_id": "i1", "segment_id": 0, "seviye": 2, "ornekleme_hz": 24000}))
        elif m["tur"] == "metin_girdi" and m["metin"] == "ikinci":
            await ws.send(json.dumps({"tur": "yanit_bitti", "istek_id": "i2", "durum": "tamam", "olcum": {}}))

    async def t():
        async with SahteSunucu(betik) as sv:
            async with NovaOturum(_ayar(sv.url), "s", []) as o:
                await o.send_client_content(turns={"parts": [{"text": "ilk"}]})
                await o.send_client_content(turns={"parts": [{"text": "ikinci"}]})   # yanıt sürüyor
                await o.send_client_content(turns={"parts": [{"text": "ucuncu"}]})
                await asyncio.sleep(0.2)
                assert [x["metin"] for x in sv.jsonlar("metin_girdi")] == ["ilk"]
                # İlk yanıt bitti → "ikinci" gider; onun yanıtı bitince "ucuncu"
                await sv.yayinla({"tur": "yanit_bitti", "istek_id": "i1", "durum": "tamam", "olcum": {}})
                await asyncio.sleep(0.3)
                assert [x["metin"] for x in sv.jsonlar("metin_girdi")] == ["ilk", "ikinci", "ucuncu"]
    asyncio.run(t())
