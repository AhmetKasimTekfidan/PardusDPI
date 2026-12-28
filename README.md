<p align="center">
  <img src="docs/kapak.png" alt="PardusDPI: GoodbyeDPI yöntemleri, Pardus için yeniden yazıldı">
</p>

<p align="center">
  <a href="https://github.com/AhmetKasimTekfidan/PardusDPI/releases/latest"><img src="https://img.shields.io/github/v/release/AhmetKasimTekfidan/PardusDPI?label=s%C3%BCr%C3%BCm&color=38bdf8" alt="Son sürüm"></a>
  <img src="https://img.shields.io/badge/Pardus-25-3fd07a" alt="Pardus 25">
  <img src="https://img.shields.io/badge/Python-3.9%2B-9b87f5" alt="Python 3.9 ve üstü">
  <img src="https://img.shields.io/badge/aray%C3%BCz-GTK%203-f5a623" alt="Arayüz GTK 3">
</p>

<p align="center">
  <b><a href="https://github.com/AhmetKasimTekfidan/PardusDPI/releases/latest">⬇ İndir</a></b> ·
  <a href="#kurulum">Kurulum</a> ·
  <a href="#ekranlar">Ekranlar</a> ·
  <a href="#nasıl-çalışır">Nasıl çalışır?</a> ·
  <a href="#komut-satırı">Komut satırı</a>
</p>

PardusDPI, [GoodbyeDPI](https://github.com/ValdikSS/GoodbyeDPI) yöntemlerinin Pardus için
Python'la yeniden yazılmış hâlidir. Bağlantıların ilk paketlerini bölerek ve sıralarını
değiştirerek, site adına bakan derin paket incelemesi (DPI) sistemlerinin nasıl çalıştığını
denemenizi sağlar. **Eğitim ve test amaçlıdır.**

## Özellikler

- **Bir kez kur, unut.** Kurulunca hemen başlar, bilgisayar her açıldığında kendiliğinden çalışır.
- **Canlı grafikler.** Ağ, bağlantı, parça, sahte paket ve DNS sayıları her saniye yenilenir.
- **Çalışan yöntemi kendi bulur.** Açılmayan sitenin adını yazın, yöntemleri sırayla dener ve işe yarayanı kaydeder.
- **11 hazır yöntem.** GoodbyeDPI'nin 1-9 modları, Türkiye ayarı ve site adını ortasından bölen Güçlü mod.
- **GoodbyeDPI seçenekleri.** Aynı adlarla hem komut satırında hem Gelişmiş sekmesinde.
- **Site listesi.** İsterseniz yalnızca seçtiğiniz sitelere dokunur.
- **Güvenli duruş.** Servis durur veya çökerse internet kesilmez.
- **Ek Python paketi istemez.** Gerekenler Pardus depolarında bulunur.

## Ekranlar

<p align="center">
  <img src="docs/baglantilar.png" alt="Bağlantılar sekmesi: canlı grafikler, site tablosu ve bilgisayar özeti">
</p>

| Performans | Parola penceresi |
|:---:|:---:|
| <img src="docs/performans.png" alt="Performans sekmesindeki büyük grafikler"> | <img src="docs/parola.png" alt="Ayar değiştirirken açılan Pardus parola penceresi"> |
| Son 5 dakikanın büyük grafikleri | Ayarları yalnızca parolasını giren yönetici değiştirir |
| **Çalışan yöntemi bul** | **Pardus menüsü** |
| <img src="docs/yontem.png" alt="Yöntem sekmesi: Türkiye yöntemi açamadı, Güçlü yöntem açtı"> | <img src="docs/menu.png" alt="Pardus menüsünde PardusDPI"> |
| Yöntemleri dener, işe yarayanı seçer | Kurulunca menüye eklenir |

Görüntüler Pardus 25.2'de, deneme amaçlı `.test` siteleriyle alındı.

## Kurulum

1. [Son sürümden](https://github.com/AhmetKasimTekfidan/PardusDPI/releases/latest) `.deb` dosyasını indirin.
2. İndirdiğiniz klasörde uçbirimi açıp kurun:

   ```bash
   sudo apt install ./pardusdpi_1.1.2_all.deb
   ```

3. Menüden **PardusDPI** uygulamasını açın.

**Bir site açılmıyorsa:** **Yöntem** sekmesinde sitenin adını yazıp **Çalışan yöntemi bul**'a basın.

**Kaldırmak için:** `sudo apt purge pardusdpi`

## Nasıl çalışır?

```mermaid
flowchart TB
    A[Tarayıcı] --> B[nftables]
    B -->|ilk paketler| C[PardusDPI servisi]
    B -->|geri kalan trafik| E[İnternet]
    C -->|bölünmüş, sırası değişmiş<br>ve sahte paketler| D{DPI}
    D -->|site adını göremez| E
```

nftables, bağlantıların yalnızca ilk paketlerini NFQUEUE ile servise verir. Servis
paketleri böler, sırasını değiştirir veya önlerine sunucuya ulaşmayan sahte paketler koyar.
Şifre çözülmez, sertifika kurulmaz.

Canlı istatistikler ve site adları yalnızca bellekte tutulur, diske yazılmaz. Her kullanıcı
yalnızca kendi sitelerini görür.

## Yöntemler

| Yöntem | Ne yapar? |
|---|---|
| **Türkiye (önerilen)** | Böler, ters sırada gönderir, kısa ömürlü sahte paket ekler, QUIC'i kapatır |
| **Güçlü** | Türkiye ayarına ek olarak site adını ortasından böler |
| **Mod 5-9** | GoodbyeDPI'nin güncel modları: otomatik TTL, yanlış sıra, yanlış sağlama |
| **Mod 1-4** | GoodbyeDPI'nin eski modları: uyumludan hızlıya |

DNS için Yandex, Quad9 veya kapalı seçilebilir.

## Komut satırı

```bash
pardusdpi durum               # servis çalışıyor mu?
pardusdpi test ornek.com      # site açılıyor mu?
pardusdpi goster              # geçerli ayarlar
pardusdpi kurallar            # nftables kuralları

sudo pardusdpi baslat         # durdur | yenile | sifirla
sudo pardusdpi bul ornek.com  # çalışan yöntemi bul ve kaydet
sudo pardusdpi ayarla -5 --set-ttl 5 --dns-addr 77.88.8.8 --dns-port 1253
```

`ayarla`, GoodbyeDPI'nin seçeneklerini aynı adlarla kabul eder
(`pardusdpi ayarla --help`). Yalnızca verilen seçenekler açık olur.

<details>
<summary><b>GoodbyeDPI'den farklar</b></summary>

- `--split-name` eklendi: site adını ortasından böler, "Güçlü" mod bunu kullanır.
- Sabit TTL, yakın sunucularda sahte paket hedefe varmasın diye kendiliğinden düşürülür.
- `--blacklist` açıkken parçalama her zaman paketi bölerek yapılır.
- DNS yönlendirme TCP sorgularını da kapsar. Yalnızca IPv4 DNS verilirse IPv6 DNS engellenir.
- `--fake-with-sni`, Firefox yerine OpenSSL biçiminde ClientHello üretir.
- `--max-payload`, bağlantının site adını taşıyan ilk isteğini hiçbir zaman atlamaz.
- `--dns-verb` iletileri çekirdek günlüğüne yazılır (`journalctl -k`).

</details>

## Sınırlar

- VPN değildir: IP adresini gizlemez, IP düzeyindeki engeli aşmaz.
- DNS yönlendirmesi şifresizdir; sorguları seçilen sağlayıcı görür.
- Yalnızca bu bilgisayardan çıkan trafiği işler.
- Pardus 25.2 XFCE ve Debian 12'de, sanal makinede ve benzetilmiş DPI ile denendi. Gerçek bir
  internet sağlayıcısının engelinde sonuç değişebilir.

## Geliştirme

```bash
python3 -m unittest discover -s tests -t .   # birim testleri
python3 build_deb.py                         # dist/ içine .deb üretir
```

| Dosya | Görevi |
|---|---|
| `pardusdpi/engine.py` | Paketleri bölen, sıralayan ve sahtelerini üreten motor |
| `pardusdpi/packets.py`, `nfqueue.py` | IP/TCP/TLS çözümleme ve NFQUEUE bağlantısı |
| `pardusdpi/rules.py` | nftables kuralları |
| `pardusdpi/settings.py` | Yöntemler, ayar dosyası ve seçenekler |
| `pardusdpi/gui.py`, `dashboard.py` | Pencere, grafikler ve tablo |
| `tests/dpi_sim.py` | Denemelerde kullanılan DPI benzetimi |

`tests/vm_*` dosyaları ağ ayarlarını değiştirir; yalnızca sanal makinede çalıştırın.

## Teşekkür

Yöntemlerin kaynağı, ValdikSS ve katkıcılarının [GoodbyeDPI](https://github.com/ValdikSS/GoodbyeDPI)
projesidir. PardusDPI bağımsız bir projedir; GoodbyeDPI ve Pardus ile resmî bir bağı yoktur.
