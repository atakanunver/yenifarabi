"""
ses/nova_oturum.py — Gemini Live `session` nesnesinin NOVA karşılığı.

`main.py::FarabiLive` Gemini'nin canlı oturumuna (send_realtime_input,
send_client_content, send_tool_response, receive) göre yazılmıştı. Bu sınıf aynı
dört çağrıyı sunar; arkasında Gemini yerine NOVA sunucusu (farabi-nova) vardır:

    mikrofon 16 kHz ─ enerji VAD (tahtada) ─ WSS ─▶ STT → LLM (CLIProxy, araçlı) → Edge TTS
    hoparlör ◀─ 24 kHz s16le (NVA1) ─────────────── (Gemini çıktısıyla aynı biçim)

Böylece alım döngüsü, UI, ders motoru ve araç yürütme DEĞİŞMEDEN çalışır.
`receive()` Gemini mesajına benzer nesneler üretir (data, server_content,
tool_call); protokol belgesi: NOVA `docs/protokol.md`.

Görsel: `send_client_content` içindeki inline_data (ekran görüntüsü) base64 olarak
`metin_girdi.gorsel`e konur; sunucu LLM'e OpenAI `image_url` olarak verir (cekcoz ile aynı biçim).

Metin turları yanıt sürerken BEKLETİLİR: Gemini Live `send_client_content`i kuyruğa alırdı, NOVA ise
yeni isteği eskisinin üstüne açıp onu iptal eder. Ders motoru bildirimi / `speak_error` /
arka plan araç mesajları öğrencinin bekleyen cevabını ya da araç turunu bozmasın diye
`yanit_bitti` gelene kadar (en çok YANIT_BEKLEME_SN) sırada tutulur.

Söz kesme (barge-in): main.py Farabi konuşurken mikrofon paketlerini `farabi_konusuyor`
bayrağıyla da gönderir. O sırada normal VAD çalışmaz; YankiKapisi (hoparlör yankısı
tahmini + gürültü tabanı, 200 ms ardışık) öğrencinin sesini ayırt ederse: `interrupted`
mesajı üretilir (main çalma kuyruğunu boşaltır), sunucuya `iptal{barge_in}` gider ve
konuşma yeni segment olarak sunucuya aktarılır. `soz_kesme="kapali"` iken bu paketler atılır.
"""

import asyncio
import base64
import collections
import inspect
import json
import logging
import ssl
import struct
import time
import uuid
from types import SimpleNamespace
from typing import Any

import websockets

from core.nova_ayar import NovaAyar
from ses.vad import EnerjiVAD, VADBasladi, VADBitti
from ses.yanki import YankiKapisi

log = logging.getLogger("nova_oturum")

CERCEVE_BAYT = 640          # 20 ms @ 16 kHz s16le
KOPUK_CERCEVE_SN = 0.8      # mikrofon kapatıldı/kesildi: açık segmenti bitir
YANIT_BEKLEME_SN = 90.0     # yanıt sürerken bekletilen metin turu için üst sınır
EL_SIKISMA_SN = 10.0
VERSIYON = "farabi-client/1"
_TUR_ESLE = {
    "OBJECT": "object", "STRING": "string", "NUMBER": "number",
    "INTEGER": "integer", "BOOLEAN": "boolean", "ARRAY": "array",
}


class NovaHatasi(ConnectionError):
    """NOVA bağlantısı kurulamadı/koptu (anahtar değeri içermez)."""


def sema_openai(sema: Any) -> Any:
    """Gemini şeması (`type: OBJECT`) → OpenAI/JSON-Schema (`type: object`), özyinelemeli."""
    if isinstance(sema, dict):
        yeni = {}
        for k, v in sema.items():
            if k == "type" and isinstance(v, str):
                yeni[k] = _TUR_ESLE.get(v.upper(), v.lower())
            else:
                yeni[k] = sema_openai(v)
        return yeni
    if isinstance(sema, list):
        return [sema_openai(x) for x in sema]
    return sema


def araclari_hazirla(bildirimler: list[dict]) -> list[dict]:
    return [
        {"name": b["name"], "description": b["description"], "parameters": sema_openai(b["parameters"])}
        for b in bildirimler
    ]


def _nva1_coz(veri: bytes) -> tuple[str, int, bytes] | None:
    if len(veri) < 24 or veri[:4] != b"NVA1":
        return None
    try:
        return str(uuid.UUID(bytes=veri[4:20])), struct.unpack("<I", veri[20:24])[0], veri[24:]
    except Exception:
        return None


def _yanit(data=None, **sc) -> SimpleNamespace:
    """Gemini LiveServerMessage'ına benzeyen, main.py'nin okuduğu alanlarla nesne."""
    server_content = None
    if sc:
        server_content = SimpleNamespace(
            interrupted=sc.get("interrupted", False),
            turn_complete=sc.get("turn_complete", False),
            output_transcription=SimpleNamespace(text=sc["cikti"]) if sc.get("cikti") else None,
            input_transcription=SimpleNamespace(text=sc["girdi"]) if sc.get("girdi") else None,
        )
    arac = sc.get("arac") if sc else None
    return SimpleNamespace(
        data=data,
        server_content=server_content,
        tool_call=SimpleNamespace(function_calls=arac) if arac else None,
        usage_metadata=None,
        session_resumption_update=None,
    )


class NovaOturum:
    def __init__(self, ayar: NovaAyar, sistem_istemi: str, bildirimler: list[dict], yeni_ders: bool = False):
        self._ayar = ayar
        self._yeni_ders = yeni_ders
        self._sistem = sistem_istemi
        self._araclar = araclari_hazirla(bildirimler)
        self._ws: Any = None
        self._okuyucu: asyncio.Task | None = None
        self._kuyruk: asyncio.Queue = asyncio.Queue()
        self._aktif_olay = asyncio.Event()
        self._gonderim_kilidi = asyncio.Lock()
        self._vad = EnerjiVAD()
        self._tampon = bytearray()
        self._segment_id = 0
        self._segment_acik = False
        self._son_cerceve_t = 0.0
        self._yanki = (
            None if ayar.soz_kesme == "kapali"
            else YankiKapisi(kulaklik=(ayar.soz_kesme == "kulaklik"))
        )
        self._son_istek_id: str | None = None   # sunucunun son yanıt isteği (iptal için)
        self._iptal_edilen: set[str] = set()    # söz kesilen istekler: gelen sesleri atılır
        self._yanitta = False                   # sunucuda yanıt sürüyor (bir istek gönderildi, yanit_bitti yok)
        self._yanit_t0 = 0.0
        self._bekleyen: collections.deque = collections.deque()  # yanıt sürerken gelen metin turları

    # ── bağlantı ────────────────────────────────────────────────────────────
    def _baglanti_kwargs(self) -> dict:
        kw: dict[str, Any] = {"max_size": 8 * 1024 * 1024, "ping_interval": 20, "ping_timeout": 20}
        basliklar = {"X-Nova-Tahta-Anahtari": self._ayar.anahtar}
        imza = inspect.signature(websockets.connect).parameters
        kw["additional_headers" if "additional_headers" in imza else "extra_headers"] = basliklar
        if self._ayar.url.startswith("wss://"):
            ctx = ssl.create_default_context(ssl.Purpose.SERVER_AUTH)
            if self._ayar.ca is not None:
                ctx.load_verify_locations(cafile=str(self._ayar.ca))
            kw["ssl"] = ctx
        return kw

    async def __aenter__(self) -> "NovaOturum":
        try:
            self._ws = await websockets.connect(self._ayar.url, **self._baglanti_kwargs())
            await self._json({"tur": "merhaba", "tahta_id": self._ayar.tahta_id, "istemci_surum": VERSIYON})
            ilk = await asyncio.wait_for(self._ws.recv(), EL_SIKISMA_SN)
            if json.loads(ilk).get("tur") != "merhaba_yanit":
                raise NovaHatasi("NOVA el sıkışması beklenmeyen yanıt verdi.")
            await self._json({
                "tur": "yapilandir", "sistem_istemi": self._sistem,
                "araclar": self._araclar, "serbest": True, "yeni_ders": self._yeni_ders,
            })
            await self._json({"tur": "oturum_baslat"})
            self._okuyucu = asyncio.create_task(self._oku())
            await asyncio.wait_for(self._aktif_olay.wait(), EL_SIKISMA_SN)
        except NovaHatasi:
            await self._kapat()
            raise
        except Exception as e:
            await self._kapat()
            raise NovaHatasi(f"NOVA bağlantısı kurulamadı: {type(e).__name__}") from None
        return self

    async def __aexit__(self, *a) -> None:
        await self._kapat()

    async def close(self) -> None:
        await self._kapat()

    async def _kapat(self) -> None:
        if self._okuyucu is not None:
            self._okuyucu.cancel()
            await asyncio.gather(self._okuyucu, return_exceptions=True)
            self._okuyucu = None
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None

    async def _json(self, veri: dict) -> None:
        async with self._gonderim_kilidi:
            await self._ws.send(json.dumps(veri, ensure_ascii=False))

    async def _bayt(self, veri: bytes) -> None:
        async with self._gonderim_kilidi:
            await self._ws.send(veri)

    # ── sunucu → main.py ────────────────────────────────────────────────────
    async def _oku(self) -> None:
        try:
            async for ham in self._ws:
                if isinstance(ham, bytes):
                    c = _nva1_coz(ham)
                    if c and c[2] and c[0] not in self._iptal_edilen:
                        self._kuyruk.put_nowait(_yanit(data=c[2]))
                    continue
                try:
                    o = json.loads(ham)
                except ValueError:
                    continue
                self._sunucu_olayi(o)
            self._kuyruk.put_nowait(NovaHatasi("NOVA bağlantısı kapandı."))
        except asyncio.CancelledError:
            raise
        except Exception as e:
            self._kuyruk.put_nowait(NovaHatasi(f"NOVA bağlantı hatası: {type(e).__name__}"))

    def _sunucu_olayi(self, o: dict) -> None:
        tur = o.get("tur")
        if tur == "oturum_durum":
            if o.get("durum") == "AKTIF":
                self._aktif_olay.set()
        elif tur == "altyazi":
            if o.get("kesin") and o.get("metin"):
                self._kuyruk.put_nowait(_yanit(girdi=o["metin"]))
        elif tur == "yanit_basladi":
            self._son_istek_id = o.get("istek_id")
        elif tur == "yanit_metin":
            if o.get("istek_id") in self._iptal_edilen:
                return
            self._kuyruk.put_nowait(_yanit(cikti=o.get("metin", "")))
        elif tur == "yanit_bitti":
            self._kuyruk.put_nowait(_yanit(turn_complete=True, interrupted=o.get("durum") == "iptal"))
            self._yanitta = False
            if self._bekleyen:
                asyncio.get_running_loop().create_task(self._bekleyeni_gonder())
        elif tur == "arac_cagir":
            if o.get("cagri_id"):
                fc = SimpleNamespace(id=o["cagri_id"], name=o.get("arac", ""), args=o.get("parametreler") or {})
                self._kuyruk.put_nowait(_yanit(arac=[fc]))
        elif tur == "hata":
            log.warning("NOVA hata: kod=%s", o.get("kod"))

    async def receive(self):
        while True:
            oge = await self._kuyruk.get()
            if isinstance(oge, Exception):
                raise oge
            yield oge

    # ── main.py → sunucu ────────────────────────────────────────────────────
    async def send_realtime_input(self, media=None, **_kw) -> None:
        """Mikrofon paketi (16 kHz s16le): 20 ms çerçevelere böl; VAD ya da (Farabi konuşurken) söz kesme kapısı."""
        if not media or not media.get("data") or self._ws is None:
            return
        konusuyor = bool(media.get("farabi_konusuyor"))
        if konusuyor and self._yanki is None and not self._segment_acik:
            return  # söz kesme kapalı: Farabi konuşurken mikrofon atılır (eski davranış)
        simdi = time.monotonic()
        if self._segment_acik and simdi - self._son_cerceve_t > KOPUK_CERCEVE_SN:
            await self._segmenti_bitir()  # mikrofon susturulmuştu: yarım segmenti kapat
            self._vad.sifirla()
            self._tampon.clear()
        self._son_cerceve_t = simdi
        self._tampon.extend(media["data"])
        while len(self._tampon) >= CERCEVE_BAYT:
            cerceve = bytes(self._tampon[:CERCEVE_BAYT])
            del self._tampon[:CERCEVE_BAYT]
            if konusuyor and not self._segment_acik:
                ev = self._yanki.cerceve_isle(cerceve, time.monotonic(), taban_db=self._vad.taban_db)
                if ev is not None:
                    await self._soz_kes(ev.on_tampon_pcm)
                continue
            if not konusuyor and self._yanki is not None and self._yanki.ardisik_sayac:
                self._yanki.sifirla()
            await self._vad_cerceve(cerceve)

    async def _vad_cerceve(self, cerceve: bytes) -> None:
        konusuyordu = self._vad.durum == "konusuyor"
        for olay in self._vad.cerceve_isle(cerceve, time.monotonic()):
            if isinstance(olay, VADBasladi):
                self._segment_id += 1
                self._segment_acik = True
                await self._json({"tur": "konusma_basladi", "segment_id": self._segment_id})
                if olay.on_tampon_pcm:
                    await self._bayt(olay.on_tampon_pcm)
                await self._bayt(cerceve)
            elif isinstance(olay, VADBitti):
                await self._bayt(cerceve)
                await self._segmenti_bitir()
        if konusuyordu and self._segment_acik and self._vad.durum == "konusuyor":
            await self._bayt(cerceve)

    async def _soz_kes(self, on_tampon_pcm: bytes) -> None:
        """Öğrenci Farabi'nin sözünü kesti: çalmayı durdur, isteği iptal et, konuşmayı yeni segment yap."""
        istek = self._son_istek_id
        if istek and istek not in self._iptal_edilen:
            self._iptal_edilen.add(istek)
            await self._json({"tur": "iptal", "istek_id": istek, "neden": "barge_in"})
        log.info("Söz kesme algılandı (istek=%s).", (istek or "-")[:8])
        self._kuyruk.put_nowait(_yanit(interrupted=True))
        self._yanki.sifirla()
        self._segment_id += 1
        self._segment_acik = True
        await self._json({"tur": "konusma_basladi", "segment_id": self._segment_id})
        if on_tampon_pcm:
            await self._bayt(on_tampon_pcm)
        self._vad.zorla_baslat(time.monotonic())

    def oynatilan_ses(self, pcm_24k: bytes) -> None:
        """Hoparlöre yazılan ses: yankı kestirimi için 20 ms çerçeve enerjileri (main._play_audio çağırır)."""
        if self._yanki is None:
            return
        for i in range(0, len(pcm_24k) - 959, 960):
            self._yanki.calinan_cerceve_ekle(pcm_24k[i:i + 960])

    async def _bekleyeni_gonder(self) -> None:
        """Sıradaki bekleyen metin turunu gönder (yanıt bitti); kalanlar onun yanit_bitti'sine kalır."""
        if self._bekleyen and not self._yanitta and self._ws is not None:
            olay = self._bekleyen.popleft()
            self._yanitta, self._yanit_t0 = True, time.monotonic()
            try:
                await self._json(olay)
            except Exception:
                self._yanitta = False

    async def _segmenti_bitir(self) -> None:
        if self._segment_acik:
            self._segment_acik = False
            self._yanitta, self._yanit_t0 = True, time.monotonic()
            await self._json({"tur": "konusma_bitti", "segment_id": self._segment_id})

    async def send_client_content(self, turns=None, turn_complete=True, **_kw) -> None:
        """Metin turu (ders motoru bildirimi, öğretmen yazısı, açılış talimatı) → LLM turu."""
        parcalar = (turns.get("parts") if isinstance(turns, dict) else getattr(turns, "parts", None)) or []
        metinler = []
        gorsel = None
        for p in parcalar:
            if isinstance(p, dict):
                if p.get("inline_data"):
                    gorsel = p["inline_data"]
                if p.get("text"):
                    metinler.append(p["text"])
            elif getattr(p, "text", None):
                metinler.append(p.text)
        metin = "\n".join(metinler).strip()
        if not metin:
            return
        olay = {"tur": "metin_girdi", "metin": metin[:8000]}
        if gorsel:
            veri = gorsel.get("data")
            olay["gorsel"] = veri if isinstance(veri, str) else base64.b64encode(veri).decode("ascii")
            olay["gorsel_mime"] = gorsel.get("mime_type") if gorsel.get("mime_type") in ("image/jpeg", "image/png") else "image/jpeg"
        if self._yanitta and time.monotonic() - self._yanit_t0 < YANIT_BEKLEME_SN:
            self._bekleyen.append(olay)   # yanıt sürüyor: yanit_bitti'de gönderilir
            return
        self._yanitta, self._yanit_t0 = True, time.monotonic()
        await self._json(olay)

    async def send_tool_response(self, function_responses=None, **_kw) -> None:
        for fr in function_responses or []:
            yanit = getattr(fr, "response", None)
            sonuc = yanit.get("result", yanit) if isinstance(yanit, dict) else yanit
            if not isinstance(sonuc, str):
                sonuc = json.dumps(sonuc, ensure_ascii=False, default=str)
            await self._json({"tur": "arac_sonuc", "cagri_id": fr.id, "sonuc": sonuc[:20000]})
