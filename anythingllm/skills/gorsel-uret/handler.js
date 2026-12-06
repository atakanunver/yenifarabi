// Atos: Farabi görsel üretimi (/api/ajan/gorsel-*) + sohbette AnythingLLM görsel kartı.
// okul-mcp'nin gorsel_uret aracı yalnız dosya adı döndürebiliyordu; MCP sonucu sohbete kart/dosya koyamaz (2026-12-06).
const path = require("path");
const { randomUUID } = require("crypto");

const SUNUCU = process.env.ANYTHINGLLM_SERVER || "/opt/anythingllm/app/server";
const FARABI = "http://127.0.0.1/api/ajan";
const TURLER = new Set(["serbest", "manuel", "arka_plan"]);
const BEKLE_MS = 90000;
const ARALIK_MS = 3000;

async function farabi(yol, anahtar, secenek = {}) {
  const r = await fetch(`${FARABI}/${yol}`, {
    ...secenek,
    headers: { "X-Farabi-Ajan-Key": anahtar, "X-Farabi-Kaynak": "atos:gorsel-uret", ...(secenek.headers || {}) },
    signal: AbortSignal.timeout(20000),
  });
  if (!r.ok) {
    const veri = await r.json().catch(() => ({}));
    throw new Error(typeof veri.detail === "string" ? veri.detail : `Farabi HTTP ${r.status}`);
  }
  return r;
}

module.exports.runtime = {
  handler: async function ({ prompt, tur = "serbest", yazi = "" }) {
    const anahtar = this.runtimeArgs?.FARABI_AJAN_KEY;
    if (!anahtar) return "Görsel üretim anahtarı yapılandırılmamış.";
    if (typeof prompt !== "string" || !prompt.trim() || prompt.length > 2000)
      return "Görsel tarifi boş olamaz ve en çok 2000 karakter olabilir.";
    if (!TURLER.has(tur)) tur = "serbest";
    yazi = typeof yazi === "string" ? yazi.trim() : "";
    if (yazi.length > 120) return "Görsel üzerindeki yazı en çok 120 karakter olabilir; kısaltın.";
    // Prompt olduğu gibi buluta gider (takvim rakamı vb. yazıyı yapay zekâ çizebilir).
    // Öğrenci adları prompt'a değil 'yazi'ya konur: buluta gitmez, sonra kodla (Türkçe yazı tipiyle) basılır.
    prompt = prompt.trim();

    const aibitat = this.super || {};
    const pendingId = randomUUID();
    aibitat.socket?.send?.("imageGenerationPending", { pendingId, prompt });
    try {
      this.introspect?.("Görsel üretiliyor (~25 sn)…");
      await farabi("gorsel-uret", anahtar, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ prompt, tur }),
      });
      let durum = { durum: "calisiyor" };
      const bitis = Date.now() + BEKLE_MS;
      while (durum.durum === "calisiyor" && Date.now() < bitis) {
        await new Promise((r) => setTimeout(r, ARALIK_MS));
        durum = await (await farabi("gorsel-durum", anahtar)).json();
      }
      if (durum.durum !== "hazir" || !durum.dosya)
        throw new Error(durum.durum === "calisiyor" ? "Görsel 90 sn içinde hazır olmadı." : "Görsel üretilemedi.");

      const sorgu = yazi ? `?yazi=${encodeURIComponent(yazi)}` : "";
      const buffer = Buffer.from(await (await farabi(`gorsel-arsiv/${encodeURIComponent(durum.dosya)}${sorgu}`, anahtar)).arrayBuffer());
      const { saveGeneratedImage } = require(path.join(SUNUCU, "utils/files"));
      const { storageFilename, fileSize } = await saveGeneratedImage({ buffer, prompt });
      const output = { type: "imageGenerationCard", payload: { storageFilename, filename: durum.dosya, fileSize, prompt } };
      if (!Array.isArray(aibitat._pendingOutputs)) aibitat._pendingOutputs = [];
      aibitat._pendingOutputs.push(output);
      // Kart hemen görseli ister; indirme ucu dosyayı sohbet kaydında aradığı için kaydı şimdi güncelle.
      if (aibitat.trackedChatId) {
        const { WorkspaceChats } = require(path.join(SUNUCU, "models/workspaceChats"));
        const { safeJSONStringify } = require(path.join(SUNUCU, "utils/helpers/chat/responses"));
        await WorkspaceChats._update(aibitat.trackedChatId, { response: safeJSONStringify({ outputs: aibitat._pendingOutputs }) });
      }
      aibitat.socket?.send?.("imageGenerationCard", { pendingId, text: `Görsel: "${prompt}"`, outputs: [output] });
      return `Görsel üretildi ve kullanıcıya gösterildi (kalan günlük hak: ${durum.kalan}/${durum.sinir}). Tek kısa cümleyle hazır olduğunu söyle; görseli tarif etme.`;
    } catch (e) {
      aibitat.socket?.send?.("imageGenerationCard", { pendingId, text: e.message, failed: true });
      return `Görsel üretilemedi: ${e.message}`;
    }
  },
};
