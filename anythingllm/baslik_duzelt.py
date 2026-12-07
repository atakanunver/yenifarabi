#!/usr/bin/env python3
"""Atos sohbet başlıklarını düzeltir: AnythingLLM'in verdiği otomatik adı ("Thread", "New Thread" ya da ilk
mesajın 22 karakterlik kesik hâli) kısa, yazımı düzgün, Her Kelimesi Büyük Harfle Başlayan bir başlıkla değiştirir.

Öneriye tıklanarak açılan sohbet öneri başlığını alır; diğerlerinde başlığı yerel model (Ollama) üretir, model
yanıt vermezse ilk mesajdan kural tabanlı başlık çıkar. Kullanıcının elle verdiği adlara dokunulmaz.
Kullanım: baslik_duzelt.py [--kuru]
"""
import argparse
import json
import re
import sqlite3
import urllib.request
from pathlib import Path

DB = "/opt/anythingllm/app/server/storage/anythingllm.db"
KATEGORI_DOSYASI = Path(__file__).with_name("oneri_kategorileri.json")
CALISMA_ALANI = "atos"
OLLAMA = "http://127.0.0.1:11434/api/generate"
MODEL = "farabi:latest"
OTOMATIK_ADLAR = {"Thread", "New Thread", "*New Thread", ""}
KISALTMALAR = {"TC", "ÖSYM", "YKS", "TYT", "AYT", "LGS", "DYK", "GPU", "MEB", "SMS", "PDF", "SEMA", "EBA"}
ISTEM = ("Aşağıdaki kullanıcı mesajına 2-5 kelimelik Türkçe bir sohbet başlığı yaz. Yazım hatalarını düzelt, her "
         "kelimenin ilk harfi büyük olsun, TC/ÖSYM/DYK gibi kısaltmalar büyük kalsın. Yalnız başlığı yaz, tırnak ve "
         "nokta koyma.\n\nMesaj: ")


def tr_buyuk(s):
    return s.replace("i", "İ").replace("ı", "I").upper()


def tr_kucuk(s):
    return s.replace("İ", "i").replace("I", "ı").lower()


def baslik_bicimle(metin):
    """Her kelimenin ilk harfi büyük (Türkçe i/İ), kısaltmalar ve sınıf adları (12-B, 9A) büyük."""
    kelimeler = []
    for k in metin.split():
        if tr_buyuk(k) in KISALTMALAR or re.fullmatch(r"\d+-?[a-zçğıöşüA-ZÇĞİÖŞÜ]", k):
            kelimeler.append(tr_buyuk(k))
        else:
            k = tr_kucuk(k) if k == tr_buyuk(k) else k  # TAMAMI BÜYÜK kelime → küçült
            kelimeler.append(re.sub(r"(^|[-/(])(\w)", lambda m: m.group(1) + tr_buyuk(m.group(2)), k))
    return " ".join(kelimeler)


def otomatik_mi(ad, ilk_mesaj):
    """AnythingLLM'in verdiği ad mı (elle verilmemiş)? İlk mesajın ilk 22 karakteri (+…) ya da varsayılan ad."""
    ad = (ad or "").strip()
    if ad in OTOMATIK_ADLAR:
        return True
    if not ilk_mesaj:
        return False
    kesik = ad.rstrip("…").strip()
    return bool(kesik) and ilk_mesaj.strip().startswith(kesik) and (ad.endswith("…") or ad == ilk_mesaj.strip())


def kural_basligi(mesaj, kelime=5):
    temiz = re.sub(r"@agent\b", " ", mesaj)
    temiz = re.sub(r"[\"'“”*?!.,:;]+", " ", temiz)
    return baslik_bicimle(" ".join(temiz.split()[:kelime])) or "Yeni Sohbet"


def oneri_basligi(mesaj, kategoriler):
    """Öneri tıklaması: prompt "<başlık> <hazır mesaj>" biçimindedir."""
    for k in kategoriler:
        if k.get("message") and mesaj.startswith(k["heading"]) and k["message"] in mesaj:
            return baslik_bicimle(k["heading"])
    return None


def model_basligi(mesaj, zaman_asimi=30):
    istek = json.dumps({"model": MODEL, "stream": False, "think": False, "keep_alive": -1,
                        "options": {"num_predict": 24, "temperature": 0.2},
                        "prompt": ISTEM + mesaj[:500]}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(OLLAMA, istek, {"Content-Type": "application/json"}),
                                    timeout=zaman_asimi) as y:
            yanit = json.load(y).get("response", "")
    except (OSError, ValueError):
        return None
    yanit = yanit.strip().splitlines()[0].strip(" \"'“”.") if yanit.strip() else ""
    return baslik_bicimle(yanit) if 1 <= len(yanit.split()) <= 7 and len(yanit) <= 60 else None


def basliklari_duzelt(db, kategoriler, model=model_basligi, kuru=False):
    satirlar = db.execute(
        "SELECT t.id, t.name, (SELECT c.prompt FROM workspace_chats c WHERE c.thread_id = t.id ORDER BY c.id LIMIT 1) "
        "FROM workspace_threads t JOIN workspaces w ON w.id = t.workspace_id WHERE w.slug = ?", (CALISMA_ALANI,)).fetchall()
    degisen = []
    for tid, ad, ilk in satirlar:
        if not ilk or not otomatik_mi(ad, ilk):
            continue
        yeni = oneri_basligi(ilk, kategoriler) or model(ilk) or kural_basligi(ilk)
        if yeni != ad:
            degisen.append((tid, ad, yeni))
    if not kuru:
        with db:
            db.executemany("UPDATE workspace_threads SET name = ? WHERE id = ?", [(y, t) for t, _, y in degisen])
    return degisen


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--kuru", action="store_true", help="DB'ye yazma, yalnız raporla")
    ap.add_argument("--db", default=DB)
    a = ap.parse_args()
    kategoriler = json.loads(KATEGORI_DOSYASI.read_text(encoding="utf-8"))
    for tid, eski, yeni in basliklari_duzelt(sqlite3.connect(a.db), kategoriler, kuru=a.kuru):
        print(f"{tid}: {eski!r} → {yeni!r}")
    if a.kuru:
        print("kuru çalıştırma: DB'ye yazılmadı")


if __name__ == "__main__":
    main()
