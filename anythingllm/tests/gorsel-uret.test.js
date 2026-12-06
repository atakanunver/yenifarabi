const { test, afterEach } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');

// AnythingLLM sunucu modüllerinin sahteleri (handler bunları ANYTHINGLLM_SERVER yolundan yükler)
const sunucu = fs.mkdtempSync(path.join(os.tmpdir(), 'atos-sunucu-'));
const yaz = (yol, kod) => { fs.mkdirSync(path.dirname(path.join(sunucu, yol)), { recursive: true }); fs.writeFileSync(path.join(sunucu, yol), kod); };
yaz('utils/files.js', 'module.exports.saveGeneratedImage = async ({ buffer }) => (global.KAYDEDILEN = buffer, { storageFilename: "img-test.png", filename: "x.png", fileSize: buffer.length });');
yaz('models/workspaceChats.js', 'module.exports.WorkspaceChats = { _update: async (id, v) => { global.GUNCELLENEN = [id, v]; } };');
yaz('utils/helpers/chat/responses.js', 'module.exports.safeJSONStringify = JSON.stringify;');
process.env.ANYTHINGLLM_SERVER = sunucu;
const { handler } = require('../skills/gorsel-uret/handler.js').runtime;

const originalFetch = global.fetch;
afterEach(() => { global.fetch = originalFetch; delete global.KAYDEDILEN; delete global.GUNCELLENEN; });

function mockFarabi(durum) {
  const cagrilar = [];
  global.fetch = async (url, secenek = {}) => {
    cagrilar.push([url, secenek.headers?.['X-Farabi-Ajan-Key']]);
    if (url.endsWith('/gorsel-uret')) return { ok: true, json: async () => ({ durum: 'calisiyor' }) };
    if (url.endsWith('/gorsel-durum')) return { ok: true, json: async () => durum };
    if (url.includes('/gorsel-arsiv/')) return { ok: true, arrayBuffer: async () => new TextEncoder().encode('PNG').buffer };
    return { ok: false, status: 404, json: async () => ({}) };
  };
  return cagrilar;
}
function baglam() {
  const gonderilen = [];
  return { gonderilen, ctx: { runtimeArgs: { FARABI_AJAN_KEY: 'k' }, introspect() {},
    super: { trackedChatId: 7, socket: { send: (tur, veri) => gonderilen.push([tur, veri]) } } } };
}

test('görseli üretir, kaydeder ve sohbete görsel kartı gönderir', async () => {
  const cagrilar = mockFarabi({ durum: 'hazir', dosya: '2026-12-06_1017_serbest.png', kalan: 9, sinir: 10 });
  const { gonderilen, ctx } = baglam();
  const sonuc = await handler.call(ctx, { prompt: ' mavi dağ ' });
  assert.match(sonuc, /gösterildi.*9\/10/);
  assert.deepEqual(cagrilar.map(([u]) => u.split('/api/ajan/')[1]), ['gorsel-uret', 'gorsel-durum', 'gorsel-arsiv/2026-12-06_1017_serbest.png']);
  assert.ok(cagrilar.every(([, k]) => k === 'k'));
  assert.equal(Buffer.from(global.KAYDEDILEN).toString(), 'PNG');
  const kart = gonderilen.find(([t]) => t === 'imageGenerationCard')[1];
  assert.equal(kart.outputs[0].type, 'imageGenerationCard');
  assert.equal(kart.outputs[0].payload.storageFilename, 'img-test.png');
  assert.equal(ctx.super._pendingOutputs.length, 1);
  assert.equal(global.GUNCELLENEN[0], 7); // indirme ucu dosyayı sohbet kaydında bulabilsin
});

test('üretim hatasında başarısız kart gönderir, dosya kaydetmez', async () => {
  mockFarabi({ durum: 'hata', dosya: null });
  const { gonderilen, ctx } = baglam();
  assert.match(await handler.call(ctx, { prompt: 'x' }), /Görsel üretilemedi/);
  assert.equal(global.KAYDEDILEN, undefined);
  assert.equal(gonderilen.find(([t]) => t === 'imageGenerationCard')[1].failed, true);
});

test('yazı istenirse model yazısız çizer, yazı kodla basılsın diye arşivden yazili istenir', async () => {
  const govdeler = [];
  const cagrilar = mockFarabi({ durum: 'hazir', dosya: '2026-12-06_1017_serbest.png', kalan: 8, sinir: 10 });
  const asil = global.fetch;
  global.fetch = async (url, secenek = {}) => { if (secenek.body) govdeler.push(JSON.parse(secenek.body)); return asil(url, secenek); };
  await handler.call(baglam().ctx, { prompt: 'bilim afişi', yazi: '  9-B Şubat Şenliği ' });
  assert.equal(govdeler[0].prompt, 'bilim afişi. Görselde hiçbir yazı, harf veya rakam olmasın.');
  assert.equal(cagrilar[2][0].split('/api/ajan/')[1], 'gorsel-arsiv/2026-12-06_1017_serbest.png?yazi=9-B%20%C5%9Eubat%20%C5%9Eenli%C4%9Fi');
});

test('yazı yoksa prompt olduğu gibi gider', async () => {
  const govdeler = [];
  mockFarabi({ durum: 'hazir', dosya: 'a.png', kalan: 8, sinir: 10 });
  const asil = global.fetch;
  global.fetch = async (url, secenek = {}) => { if (secenek.body) govdeler.push(JSON.parse(secenek.body)); return asil(url, secenek); };
  await handler.call(baglam().ctx, { prompt: ' kırmızı tesla ' });
  assert.equal(govdeler[0].prompt, 'kırmızı tesla');
});

test('120 karakterden uzun yazı Farabi’yi çağırmaz', async () => {
  const cagrilar = mockFarabi({});
  assert.match(await handler.call(baglam().ctx, { prompt: 'x', yazi: 'y'.repeat(121) }), /120 karakter/);
  assert.equal(cagrilar.length, 0);
});

test('boş tarif ve eksik anahtar Farabi’yi çağırmaz', async () => {
  const cagrilar = mockFarabi({});
  assert.match(await handler.call(baglam().ctx, { prompt: '  ' }), /boş olamaz/);
  assert.match(await handler.call({ runtimeArgs: {}, super: {} }, { prompt: 'x' }), /anahtarı/);
  assert.equal(cagrilar.length, 0);
});
