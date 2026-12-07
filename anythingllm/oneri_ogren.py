#!/usr/bin/env python3
"""Atos önerilerini kullanıcı promptlarından öğrenir.

Yalnız kullanıcı promptlarını (workspace_chats.prompt; yanıtlar değil) okur,
oneri_kategorileri.json'daki desenlerle kategorilere ayırır (ilk eşleşen kazanır),
yeni istekler daha ağır basacak şekilde (yarı ömür 30 gün) sayar ve en sık
ONERI_SAYISI kategorinin hazır promptunu Atos önerileri yapar.
Öneriye tıklanarak gönderilen promptlar sayılmaz (öneri kendini beslemesin).
Kullanım: oneri_ogren.py [--kuru]   (--kuru: yalnız raporla, DB'ye yazma)
"""
import argparse
import json
import re
import sqlite3
import time
from pathlib import Path

DB = "/opt/anythingllm/app/server/storage/anythingllm.db"
KATEGORI_DOSYASI = Path(__file__).with_name("oneri_kategorileri.json")
CALISMA_ALANI = "atos"
YARI_OMUR_GUN = 30
ONERI_SAYISI = 12


def normalle(metin):
    return metin.replace("İ", "i").replace("I", "ı").lower().strip()


def kategorileri_yukle(yol=KATEGORI_DOSYASI):
    kategoriler = json.loads(Path(yol).read_text(encoding="utf-8"))
    for k in kategoriler:
        k["_desen"] = re.compile("|".join(k["desen"]))
    return kategoriler


def siniflandir(prompt, kategoriler):
    p = normalle(prompt)
    return next((k for k in kategoriler if k["_desen"].search(p)), None)


def puanla(promptlar, kategoriler, simdi):
    """promptlar: [(metin, zaman_sn)] → ({heading: puan}, [kategorisiz metinler])"""
    oneri_metinleri = [normalle(k["message"]) for k in kategoriler if k["message"]]
    puan, kategorisiz = {}, []
    for metin, zaman in promptlar:
        if any(m in normalle(metin) for m in oneri_metinleri):
            continue
        k = siniflandir(metin, kategoriler)
        if k is None:
            kategorisiz.append(metin)
            continue
        yas_gun = max(0.0, (simdi - zaman) / 86400)
        puan[k["heading"]] = puan.get(k["heading"], 0.0) + 0.5 ** (yas_gun / YARI_OMUR_GUN)
    return puan, kategorisiz


def sec(puan, kategoriler, n=ONERI_SAYISI):
    """"sabit" kategoriler her zaman; kalan yerlere puanı en yüksekler. Sonuç puana göre
    sıralı; eşitlikte (ör. hiç sorulmamış) dosya sırası korunur."""
    def sira(k):
        return -puan.get(k["heading"], 0.0)

    sabit = [k for k in kategoriler if k["message"] and k.get("sabit")]
    ogrenilen = sorted((k for k in kategoriler if k["message"] and not k.get("sabit")), key=sira)
    return sorted(sabit + ogrenilen[: max(0, n - len(sabit))], key=sira)


def promptlari_oku(db):
    satirlar = db.execute(
        "SELECT c.prompt, c.createdAt FROM workspace_chats c "
        "JOIN workspaces w ON w.id = c.workspaceId WHERE w.slug = ?",
        (CALISMA_ALANI,),
    ).fetchall()
    return [(p or "", z / 1000) for p, z in satirlar]


def onerileri_yaz(db, secilenler):
    """Öneriler değiştiyse tabloyu yeniler; değişiklik olduysa True döner."""
    ws = db.execute("SELECT id FROM workspaces WHERE slug = ?", (CALISMA_ALANI,)).fetchone()[0]
    mevcut = db.execute(
        "SELECT heading, message FROM workspace_suggested_messages WHERE workspaceId = ? ORDER BY id",
        (ws,),
    ).fetchall()
    yeni = [(k["heading"], k["message"]) for k in secilenler]
    if mevcut == yeni:
        return False
    with db:
        db.execute("DELETE FROM workspace_suggested_messages WHERE workspaceId = ?", (ws,))
        db.executemany(
            "INSERT INTO workspace_suggested_messages (workspaceId, heading, message, createdAt, lastUpdatedAt) "
            "VALUES (?, ?, ?, datetime('now'), datetime('now'))",
            [(ws, h, m) for h, m in yeni],
        )
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--kuru", action="store_true", help="DB'ye yazma, yalnız raporla")
    ap.add_argument("--db", default=DB)
    args = ap.parse_args()

    kategoriler = kategorileri_yukle()
    db = sqlite3.connect(args.db)
    puan, kategorisiz = puanla(promptlari_oku(db), kategoriler, time.time())
    secilenler = sec(puan, kategoriler)

    for k in sorted(kategoriler, key=lambda k: -puan.get(k["heading"], 0.0)):
        isaret = "*" if k in secilenler else ("-" if not k["message"] else " ")
        print(f"{isaret} {puan.get(k['heading'], 0.0):6.2f}  {k['heading']}" + (f"  ({k['not']})" if k.get("not") else ""))
    print(f"kategorisiz {len(kategorisiz)} prompt (son 15):")
    for m in kategorisiz[-15:]:
        print("   ", m.replace("\n", " ")[:120])

    if args.kuru:
        print("kuru çalıştırma: DB'ye yazılmadı")
    else:
        print("öneriler güncellendi" if onerileri_yaz(db, secilenler) else "öneriler değişmedi")


if __name__ == "__main__":
    main()
