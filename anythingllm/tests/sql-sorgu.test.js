const test = require("node:test");
const assert = require("node:assert/strict");
const okul = require("../skills/_ortak/okul.js");
const { handler } = require("../skills/sql-sorgu/handler.js").runtime;

function ajan() {
  return { super: {}, introspect() {}, runtimeArgs: {} };
}

test("iki boş sonuçtan sonra araç durur, sorgu artık çalışmaz", async (t) => {
  let cagri = 0;
  t.mock.method(okul, "sorgula", async () => (cagri++, { kolonlar: ["a"], satirlar: [] }));
  const a = ajan();
  assert.match(await handler.call(a, { sorgu: "SELECT 1 WHERE ara(ad_soyad,'x')" }), /eşleşen kayıt yok/);
  assert.match(await handler.call(a, { sorgu: "SELECT 2 WHERE ara(ad_soyad,'y')" }), /^DUR/);
  assert.match(await handler.call(a, { sorgu: "SELECT 3" }), /^DUR/);
  assert.equal(cagri, 2);
});

test("aynı sorgu tekrarlanmaz; dolu sonuç sayacı artırmaz", async (t) => {
  let cagri = 0;
  t.mock.method(okul, "sorgula", async () => (cagri++, { kolonlar: ["a"], satirlar: [[1]] }));
  const a = ajan();
  assert.match(await handler.call(a, { sorgu: "SELECT a FROM t" }), /^Bugün: [^\n]+\na\n1$/);
  assert.match(await handler.call(a, { sorgu: "select  a from t" }), /zaten çalıştı/);
  assert.match(await handler.call(a, { sorgu: "SELECT b FROM t" }), /^Bugün: [^\n]+\na\n1$/);
  assert.equal(cagri, 2);
});

test("üç hatadan sonra durur; yeni sohbet isteği sıfırdan başlar", async (t) => {
  t.mock.method(okul, "sorgula", async () => {
    throw new Error("Sorgu çalışmadı: sözdizimi");
  });
  const a = ajan();
  assert.match(await handler.call(a, { sorgu: "S1" }), /sözdizimi/);
  assert.match(await handler.call(a, { sorgu: "S2" }), /sözdizimi/);
  assert.match(await handler.call(a, { sorgu: "S3" }), /^DUR/);
  assert.match(await handler.call(ajan(), { sorgu: "S1" }), /sözdizimi/);
});

test("aynı WebSocket oturumunda sonraki kullanıcı mesajında sayaç sıfırlanır", async (t) => {
  let cagri = 0;
  t.mock.method(okul, "sorgula", async () => (cagri++, { kolonlar: ["a"], satirlar: [] }));
  const oturum = { chats: [{ from: "user", content: "ilk soru" }] };
  const a = { super: oturum, introspect() {}, runtimeArgs: {} };
  assert.match(await handler.call(a, { sorgu: "SELECT 1" }), /eşleşen kayıt yok/);
  assert.match(await handler.call(a, { sorgu: "SELECT 2" }), /^DUR/);
  assert.match(await handler.call(a, { sorgu: "SELECT 3" }), /^DUR/);
  // Aynı oturumda yeni kullanıcı mesajı geldi (aibitat.continue -> chats büyür)
  oturum.chats.push({ from: "agent", content: "bulunamadı" }, { from: "user", content: "ikinci soru" });
  assert.match(await handler.call(a, { sorgu: "SELECT 1" }), /eşleşen kayıt yok/);
  assert.equal(cagri, 3);
});

test("sonuç metni sunucunun bugünkü tarihini (Europe/Istanbul) taşır; model tarih uydurmaz", () => {
  const an = new Date("2026-12-09T22:30:00Z"); // İstanbul'da 10 Aralık 01:30
  assert.equal(okul.bugunSatiri(an), "Bugün: 2026-12-10 Perşembe (dün: 2026-12-09)");
  assert.match(okul.tabloMetni({ kolonlar: ["a"], satirlar: [[1]] }), /^Bugün: \d{4}-\d{2}-\d{2} /);
  assert.match(okul.tabloMetni({ kolonlar: ["a"], satirlar: [] }), /^Bugün: .*\n.*eşleşen kayıt yok/);
});
