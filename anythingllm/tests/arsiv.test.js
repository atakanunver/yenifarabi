const { test, afterEach } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');

// AnythingLLM dosya kütüphanesinin sahtesi (cikti.dosyaKaydet ANYTHINGLLM_SERVER yolundan yükler)
const sunucu = fs.mkdtempSync(path.join(os.tmpdir(), 'atos-arsiv-'));
const lib = path.join(sunucu, 'utils/agents/aibitat/plugins/create-files/lib.js');
fs.mkdirSync(path.dirname(lib), { recursive: true });
fs.writeFileSync(lib, `module.exports = {
  saveGeneratedFile: async (a) => (global.KAYIT = a, { filename: a.fileType + '-00000000-0000-0000-0000-000000000000.' + a.extension, displayFilename: a.displayFilename, fileSize: a.buffer.length }),
  registerOutput: (aibitat, tur, payload) => (global.CIKTI = [tur, payload]),
};`);
process.env.ANYTHINGLLM_SERVER = sunucu;
const { handler } = require('../skills/arsiv/handler.js').runtime;

const originalFetch = global.fetch;
afterEach(() => { global.fetch = originalFetch; delete global.KAYIT; delete global.CIKTI; });

function mockArsiv(belge) {
  const cagrilar = [];
  global.fetch = async (url) => {
    cagrilar.push(url.replace('http://arsiv.test', ''));
    if (url.includes('/api/documents/')) return { ok: true, json: async () => belge };
    if (url.endsWith('/download')) return { ok: true, arrayBuffer: async () => new TextEncoder().encode('BELGE').buffer };
    return { ok: false, status: 404 };
  };
  return cagrilar;
}
function baglam() {
  const gonderilen = [];
  return { gonderilen, ctx: { runtimeArgs: { ARSIV_URL: 'http://arsiv.test' }, super: { socket: { send: (t, v) => gonderilen.push([t, v]) } } } };
}

test('indir: belgeyi indirme kartıyla sohbete ekler, uzantı korunur', async () => {
  const cagrilar = mockArsiv({ filename: 'Ses Kaydı 2019.MP3', size_bytes: 5 });
  const { gonderilen, ctx } = baglam();
  assert.match(await handler.call(ctx, { islem: 'indir', id: 42 }), /İndirme kartı/);
  assert.deepEqual(cagrilar, ['/api/documents/42', '/api/files/42/download']);
  assert.equal(global.KAYIT.fileType, 'arsiv'); // depolama adı yalnız harfli tür ister (mp3 rakam içerir)
  assert.equal(global.KAYIT.extension, 'mp3');
  assert.equal(global.KAYIT.displayFilename, 'Ses Kaydı 2019.MP3');
  assert.equal(Buffer.from(global.KAYIT.buffer).toString(), 'BELGE');
  assert.equal(gonderilen[0][0], 'fileDownloadCard');
  assert.equal(global.CIKTI[1].storageFilename, 'arsiv-00000000-0000-0000-0000-000000000000.mp3');
});

test('indir: 50 MB üstü belgeyi indirmez', async () => {
  const cagrilar = mockArsiv({ filename: 'video.mp4', size_bytes: 60 * 1024 * 1024 });
  assert.match(await handler.call(baglam().ctx, { islem: 'indir', id: 7 }), /çok büyük/);
  assert.deepEqual(cagrilar, ['/api/documents/7']);
  assert.equal(global.KAYIT, undefined);
});

test('indir: id yoksa arşive gitmez', async () => {
  const cagrilar = mockArsiv({});
  assert.equal(await handler.call(baglam().ctx, { islem: 'indir' }), 'id gerekli.');
  assert.equal(cagrilar.length, 0);
});
