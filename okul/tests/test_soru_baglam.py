"""Bağlamı (kaynak metin / şekil / grafik / harita) gösterilmeyen görselsiz soruları eleyen filtre."""

import re

import pytest
from kaynaklar import arena_soru, soru

_DESEN = re.compile(soru.BAGLAM_DESEN.replace(r"\y", r"\b"), re.IGNORECASE)


def test_filtre_ve_arena_paylasimi():
    assert soru.BAGLAM_DESEN in soru._FILTRE
    assert soru.BAGLAM_DESEN in arena_soru._F
    assert "soru !~*" in soru._FILTRE
    assert "s.soru !~*" in arena_soru._F
    assert "soru_gorsel" in soru._FILTRE and "g.soru_id = s.id" in arena_soru._F
    assert "soru.id" not in arena_soru._F.replace("s.id", "")
    assert "%" not in soru.BAGLAM_DESEN and "'" not in soru.BAGLAM_DESEN


@pytest.mark.parametrize(
    "metin",
    [
        "Metne göre Yüce Allah'ın kudretini anlamak için hangi olaylara ibretle bakılmalıdır?",
        "Osmanlı ordusunun aldığı önlemler arasında hangisi metinde açıkça belirtilmiştir?",
        "Çad Gölü'nün küçülmesine neden olan faktörler arasında hangisi METİNDE yer almaz?",
        "'Rotterdam'da Okumayı Bırakıp Sokaklara Çıktım' metninde anlatıcının tutumu nasıldır?",
        "Kaynak A'da, Osmanlıların Rönesans bilimini tanımalarına vesile olan grup hangisidir?",
        "Kaynak İ'de belirtildiğine göre Timur savaş öncesi hangi önlemi almıştır?",
        "1908-1918 döneminde kaynak metinde listelenen gelişmelerden hangisi bir savaş olayıdır?",
        "Kaynak metne göre 18. yüzyılda işçi sınıfının alım gücünü artıran neden nedir?",
        "Verilen verilere göre Balkan Savaşları sonucunda Müslüman nüfusun en çok azaldığı bölge hangisidir?",
        "Verilen bilgilere göre fethedilen kalelerin kronolojik sıralaması hangisidir?",
        "Verilen kare, dikdörtgen ve eşkenar dörtgen alan formüllerine göre alanlar farkı kaçtır?",
        "Harita üzerinde gösterilen taralı alanların hangisinde yer şekilleri engel oluşturur?",
        "Kavram haritasına göre 'Dil Engelleri' hangi üst başlık altında birleştirilmiştir?",
        "Aşağıda bir fabrikadaki üretim bantlarına ait doğrusal değişimleri gösteren grafikler yer almaktadır.",
        "Tablodaki verilere göre hangi ilin nüfus artış hızı en yüksektir?",
        "Grafikteki eğriye göre cismin 4. saniyedeki ivmesi kaç m/s²'dir?",
        "Görselde belirtilen bitkilere özgü fizyolojik durum aşağıdakilerden hangisidir?",
        "Şekildeki sürtünmesiz düzlemde K cisminin ivmesi kaçtır?",
        "Şekil I, II ve III'te verilen K makarası ve L dişlisinden hangileri döner?",
        "Yukarıdaki sistemde 50 kg kütleli cismin en alt noktadaki ivmesi kaçtır?",
        "Aşağıda gösterilen petri kabına X bakteri türünün ekimi yapılmıştır.",
        "Bu parçadaki altı çizili sözcüğün anlamı aşağıdakilerden hangisidir?",
        "Şiirde 'yirmi yılın tâze bahârı' ifadesiyle anılan duygu hangisidir?",
    ],
)
def test_baglami_eksik_sorular_yakalanir(metin):
    assert _DESEN.search(metin), f"Yakalanmadı: {metin}"


@pytest.mark.parametrize(
    "metin",
    [
        "Aşağıdakilerden hangisi Türkiye'nin en yüksek dağıdır?",
        "Karadeniz Bölgesi'nde yer şekilleri ulaşımı nasıl etkiler?",
        "Kuvvet dengeli bir şekilde uygulandığında cisim nasıl hareket eder?",
        "Karbon elementi ile ilgili aşağıda verilen bilgilerden hangisi yanlıştır?",
        "I. Yapay doku üretimi II. Nanorobot teknolojisi Yukarıdakilerden hangileri biyoteknoloji uygulamasıdır?",
        "Konum-zaman (x-t) grafiğinde eğimi negatif olan bir aracın hızı hakkında ne söylenebilir?",
        "Şiirde tek satırdan oluşan en küçük nazım birimine ne ad verilir?",
        "Sesli okuma türünde okurun metne uygun ahenk katması hangi beceriyle ilgilidir?",
        "Locke'a göre insanlar maddi varlıklarla hangi unsurlar aracılığıyla ilişki kurarlar?",
        "Dilin kullanım alanına göre konuşmanın içeriğini belirlerken hangi alanlar dikkate alınır?",
    ],
)
def test_normal_sorular_elenmez(metin):
    assert not _DESEN.search(metin), f"Yanlış pozitif: {metin}"
