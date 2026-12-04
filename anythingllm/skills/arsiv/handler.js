const YOL_ONEKI = /^\/srv\/dev-disk-by-uuid-[^/]+\//;
const kisa = (y) => String(y || "").replace(YOL_ONEKI, "");

async function istek(taban, yol, govde, ms) {
  let y;
  try {
    y = await fetch(taban + yol, {
      method: govde ? "POST" : "GET",
      headers: govde ? { "Content-Type": "application/json" } : {},
      body: govde ? JSON.stringify(govde) : undefined,
      signal: AbortSignal.timeout(ms),
    });
  } catch {
    throw new Error("Belge arşivine ulaşılamadı.");
  }
  if (!y.ok) throw new Error(`Arşiv hatası ${y.status}.`);
  return y.json();
}

module.exports.runtime = {
  handler: async function ({ islem, sorgu, id, uzanti, kategori }) {
    try {
      const taban = String((this.runtimeArgs || {}).ARSIV_URL || "http://debian.local:8085").replace(/\/+$/, "");
      islem = String(islem || "").toLowerCase();
      const suz = {};
      if (uzanti && !/^\.?xlsx?$/i.test(String(uzanti))) suz.ext = uzanti; // .xls/.xlsx ayrı sayıldığı için Excel süzgeci kullanılmaz
      if (kategori) suz.category = kategori;
      if (islem === "ara") {
        if (!sorgu) return "sorgu gerekli.";
        const d = await istek(taban, "/api/search?" + new URLSearchParams({ q: sorgu, limit: "15", ...suz }), null, 30000);
        if (!d.results?.length) return "Arşivde eşleşen belge yok.";
        return `Arşiv: ${d.total} sonuç (ilk ${d.results.length}):\n` +
          d.results.map((x) => `${x.id} | ${x.filename} | ${kisa(x.path)} | ${x.category || ""}`).join("\n") +
          "\nKaynak: belge arşivi (debian). Metin için islem=belge ve id kullan.";
      }
      if (islem === "belge") {
        if (!id) return "id gerekli.";
        const d = await istek(taban, `/api/documents/${Number(id)}`, null, 30000);
        const metin = String(d.preview_text || "").slice(0, 3000);
        return `${d.filename} | ${kisa(d.path)} | ${d.category || ""}\n` + (metin || "(metin çıkarılamamış)") + "\nKaynak: belge arşivi, belge " + Number(id);
      }
      if (islem === "sor") {
        if (!sorgu) return "sorgu gerekli.";
        const d = await istek(taban, "/api/ask", { question: sorgu, ...suz }, 120000);
        const k = (d.sources || []).slice(0, 5).map((x, i) => `[${i + 1}] ${x.id} | ${x.filename}`).join("\n");
        return `${d.answer || "Cevap yok."}\n\nKaynaklar (cevap küçük modelden, doğrula):\n${k}`;
      }
      return "islem ara, belge veya sor olmalı.";
    } catch (e) {
      return e.message;
    }
  },
};
