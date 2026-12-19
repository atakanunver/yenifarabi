"""soruhavuzu/denetci.py — üretilen soruları AGY (Antigravity CLI) ile kaynak metne karşı denetler.

Kullanıcı kararı (2026-10-05): sorular yerel Ollama'da üretilir, üretim bitince AGY tüm havuzu tek
seferde denetler. Çağrı başına ~12k token sabit AGY maliyeti olduğu için tek çalıştırma içinde
sorular 100'lük paketler hâlinde, kaynak metinleriyle birlikte gönderilir."""

import json
import subprocess
from pathlib import Path

from soruhavuzu import vt

AGY = "/home/ata/.local/bin/agy"
SEMA = Path(__file__).with_name("agy_sema.json")
CALISMA_DIZINI = Path("/tmp/soruhavuzu-agy")
METIN_AZAMI = 2500
# Linux tek argüman sınırı MAX_ARG_STRLEN = 131072 bayt; istem agy'ye `-p <istem>` ile
# argüman olarak gider. 2026-10-07 23:01'de 100 soruluk, kaynakları farklı bir paket
# bunu aştı → OSError E2BIG, servis failed. agy `-p -` ile stdin OKUMUYOR ("-"yi istem
# sanıyor, 2026-10-08 denendi) — bu yüzden paket bayt sınırına göre küçültülür.
ISTEM_AZAMI_BAYT = 120_000


def istem(paket: list[dict]) -> str:
    bloklar, goruldu = [], set()
    for s in paket:
        if s["birim_id"] not in goruldu:
            goruldu.add(s["birim_id"])
            bloklar.append(
                f"\n### KAYNAK {s['birim_id']}\n{s['birim_metin'][:METIN_AZAMI]}"
            )
        secenekler = " | ".join(
            f"{'ABCDE'[i]}) {x}" for i, x in enumerate(s["secenekler"])
        )
        bloklar.append(
            f"- id={s['id']} (kaynak {s['birim_id']}, {s['ders']} {s['sinif']}. sınıf, "
            f"zorluk {s['zorluk']}): {s['soru']}\n  Şıklar: {secenekler}\n"
            + (f"  Kazanım: {s['kazanim_metin']}\n" if s.get("kazanim_metin") else "")
            +
            f"  Doğru: {'ABCDE'[s['dogru_index']]} / kısa cevap: {s['kisa_cevap']}"
        )
    return (
        "Sen bir MEB lise soru denetçisisin. Aşağıdaki her soruyu müfredatına ve ilgili KAYNAK metne göre denetle.\n"
        "Geçerli sayılması için:\n"
        "1. MÜFREDAT VE BAĞLAM KURALLARI: 9, 10 ve 11. SINIF SORULARI Türkiye Yüzyılı Maarif Modeli kapsamındadır; gerçek bir hayat durumu, "
        "deney, olay veya problem senaryosu içermelidir (kuru ezber/tanım ise GEÇERSİZ: neden: bağlam yetersiz/ezber). "
        "12. SINIF SORULARI İSE YKS MÜFREDATINA TABİDİR; 12. sınıf sorularında bağlam zorunluluğu yoktur, YKS formatına uygun kavramsal/analitik soru olması yeterlidir (12. sınıfı 'bağlam yetersiz' diye REDDETME).\n"
        "2. DOĞRULUK VE NETLİK: İşaretli şık ve kısa cevap doğru, tek doğru şık var, soru açık ve "
        "tek başına anlaşılır, kaynak metinle uyumlu, sınıf düzeyine uygun.\n"
        "3. GÜÇLÜ ÇELDİRİCİ: Çeldiriciler kavram yanılgılarına ve mantıklı alternatiflere dayanmalı.\n"
        "4. DERSİN KENDİ BİLGİSİ: Belirtilen dersin kendi bilgisini/becerisini ölçmeli; bağlamdan kopuk alakasız magazinel/ders dışı ayrıntılar GEÇERSİZ.\n"
        "5. GÖRSEL ATIFI OLMAMALI: 'şekildeki', 'grafiğe göre', 'tabloya göre', 'haritada gösterilen' gibi öğrencinin göremeyeceği görsellere atıf varsa GEÇERSİZ (neden: şekil atfı).\n"
        "6. KAZANIM UYUMU: Kazanımı belirtilmiş soru o kazanımı ölçmüyorsa GEÇERSİZ (neden: kazanım dışı).\n"
        "Dosya oluşturma, araç kullanma; yalnızca her id için bir karar içeren JSON döndür: "
        '{"kararlar": [{"id": 1, "gecerli": true, "neden": "kısa gerekçe"}]}\n'
        + "\n".join(bloklar)
    )


def yaniti_coz(cikti: str, paket_idleri: set[int]) -> dict[int, tuple[bool, str]]:
    try:
        dis = json.loads(cikti)
        yapisal = dis.get("structured_output") if isinstance(dis, dict) else None
        if isinstance(yapisal, dict) and "kararlar" in yapisal:
            kararlar = yapisal["kararlar"]
        else:
            ic = dis.get("response", "") if isinstance(dis, dict) else ""
            ic = ic.strip().removeprefix("```json").removeprefix("```").strip()
            # AGY bazen JSON'u iki kez art arda yazar; yalnızca ilk nesneyi al
            kararlar = json.JSONDecoder().raw_decode(ic)[0].get("kararlar", [])
    except (json.JSONDecodeError, AttributeError, TypeError):
        return {}
    sonuc = {}
    for k in kararlar if isinstance(kararlar, list) else []:
        if (
            isinstance(k, dict)
            and k.get("id") in paket_idleri
            and isinstance(k.get("gecerli"), bool)
        ):
            sonuc[k["id"]] = (k["gecerli"], str(k.get("neden", ""))[:500])
    return sonuc


def agy_cagir(istem: str, zaman_asimi_sn: int = 900) -> str:
    CALISMA_DIZINI.mkdir(exist_ok=True)
    r = subprocess.run(
        [
            AGY,
            "-p",
            istem,
            "--output-format",
            "json",
            "--json-schema",
            str(SEMA),
            "--model",
            "gemini-4-neon-high",
            "--mode",
            "plan",
            "--print-timeout",
            f"{zaman_asimi_sn}s",
        ],
        cwd=CALISMA_DIZINI,
        capture_output=True,
        text=True,
        timeout=zaman_asimi_sn + 30,
    )
    return r.stdout


def paket_denetle(conn, boyut: int = 100, cagir=agy_cagir, birimler: list[int] | None = None) -> int:
    paket = vt.denetlenecekler(conn, boyut, birimler)
    if not paket:
        return 0
    for s in paket:
        if isinstance(s["secenekler"], str):
            s["secenekler"] = json.loads(s["secenekler"])
    metin = istem(paket)
    while len(metin.encode()) > ISTEM_AZAMI_BAYT and len(paket) > 1:
        paket = paket[: max(1, len(paket) * 9 // 10)]  # kalanlar sonraki pakete
        metin = istem(paket)
    kararlar = yaniti_coz(cagir(metin), {s["id"] for s in paket})
    for sid, (gecerli, neden) in kararlar.items():
        vt.denetim_yaz(conn, sid, "onayli" if gecerli else "red", f"agy: {neden}")
    return len(kararlar)
