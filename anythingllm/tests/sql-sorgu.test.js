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

test("tek günlük yoklama SQL'i turda bir kez okul-liste'ye yönlendirilir; ikincisi çalışır", async (t) => {
  let cagri = 0;
  t.mock.method(okul, "sorgula", async () => (cagri++, { kolonlar: ["a"], satirlar: [[1]] }));
  const a = ajan();
  const tekGun = "SELECT j.value FROM etut_yoklama y, json_each(y.yok_isimleri) j WHERE y.tarih = (SELECT tarih FROM simdi)";
  assert.match(await handler.call(a, { sorgu: tekGun }), /okul-liste.*tur=yoklama/);
  assert.equal(cagri, 0);
  assert.match(await handler.call(a, { sorgu: tekGun + " ORDER BY 1" }), /^Bugün:/);
  assert.equal(cagri, 1);
});

test("çok günlük / tarih süzgeçsiz yoklama analizi doğrudan çalışır", async (t) => {
  let cagri = 0;
  t.mock.method(okul, "sorgula", async () => (cagri++, { kolonlar: ["a"], satirlar: [[1]] }));
  for (const sorgu of [
    "SELECT count(*) FROM yoklama_onbellek WHERE tarih BETWEEN '2026-12-01' AND '2026-12-10'",
    "SELECT tarih, count(*) FROM yoklama_onbellek WHERE tarih >= '2026-12-01' GROUP BY tarih",
    "SELECT tarih FROM yoklama_onbellek y, json_each(y.yok_isimleri) j WHERE ara(j.value,'ali')",
  ]) assert.match(await handler.call(ajan(), { sorgu }), /^Bugün:/);
  assert.equal(cagri, 3);
});

test("bir turda en fazla 4 sorgu çalışır (aynı veriyi biçim değiştirerek tekrar sorma döngüsü)", async (t) => {
  let cagri = 0;
  t.mock.method(okul, "sorgula", async () => (cagri++, { kolonlar: ["a"], satirlar: [[1]] }));
  const a = ajan();
  for (let i = 1; i <= 4; i++) assert.match(await handler.call(a, { sorgu: `SELECT ${i}` }), /^Bugün:/);
  assert.match(await handler.call(a, { sorgu: "SELECT 5" }), /^DUR/);
  assert.equal(cagri, 4);
});
