---
coverLogos: ["/assets/images/cover-logos/ario.svg"]
slug: ar-io-gateway-telegram-izleme-botu-kurulum-rehberi
date: 2026-12-09
title: "AR.IO Gateway Telegram İzleme Botu Kurulum Rehberi"
description: "Ubuntu VPS üzerinde AR.IO Gateway sağlığını, Arweave blok yüksekliğini ve TLS sertifikasının kalan süresini Telegram’dan izleyin."
---

# AR.IO Gateway Telegram İzleme Botu Kurulum Rehberi

Bu rehber, Ubuntu VPS üzerinde çalışan bir AR.IO Gateway için Telegram üzerinden sağlık, Arweave blok yüksekliği ve TLS sertifika süresi takibini kurar.

## Kurulumdan önce

- Gateway’in HTTPS adresi hazır olmalı.
- Telegram’da `@BotFather` üzerinden oluşturduğun botun API token’ı yanında olmalı. Mevcut botunu kullanabilirsin. Token’ı yalnızca sunucudaki gizli kurulum istemine gir.
- Kurulum için `sudo` yetkisi gerekir.

## Paketi indir ve çalıştır

```bash
sudo apt update
sudo apt install -y curl unzip python3

ario_install_dir="$(mktemp -d)"
curl -fL -o "$ario_install_dir/ario-telegram-monitor.zip" \
  https://koltigin.xyz/downloads/ario/ario-telegram-monitor.zip &&
unzip -q "$ario_install_dir/ario-telegram-monitor.zip" -d "$ario_install_dir" &&
rm -- "$ario_install_dir/ario-telegram-monitor.zip" &&
sudo bash "$ario_install_dir/install-ario-monitor.sh"
```

## Telegram botunu eşleştir

1. Menüden **Türkçe** veya **English** seç.
2. BotFather token’ını ve gateway adresini gir (`https://ario.ornekalanadi.com`).
3. Cloudflare proxy kullanıyorsan ve Nginx aynı sunucuda 443 portunu dinliyorsa, origin adresi olarak `127.0.0.1` girebilirsin. Bu alan isteğe bağlıdır.
4. Otomatik rapor sıklığını seç: 30 dakika, 1 saat, 3 saat, 12 saat veya 24 saat. Varsayılan 24 saattir.
5. Kurulumun gösterdiği tek kullanımlık `/start KOD` komutunu botuna özel mesaj olarak gönder. Script Chat ID’yi otomatik alır ve Telegram’a ilk durum mesajını yollar.
6. Kurulum `ario-monitor.service` servisini etkinleştirir. Telegram’dan `/durum` veya `/status` göndererek kontrol et.

## Durum ve loglar

```bash
systemctl status ario-monitor.service --no-pager
sudo journalctl -u ario-monitor.service -n 50 --no-pager
```

Bot `/height` üzerinden Arweave ağının blok yüksekliğini okur. Yerel indeksleme ilerlemesi ayrı bir ölçümdür. Gateway sağlık kontrolü başarısız olursa veya TLS sertifikası doğrulanamazsa bot uyarı gönderir. Sertifika süresi için varsayılan uyarı eşiği 14 gündür.

## Telegram botunu kaldırma

Aşağıdaki komutlar sunucudaki izleyiciyi durdurur, otomatik başlangıcı kapatır ve kayıtlı Telegram ayarlarını siler. Telegram’daki bot hesabın kalır.

```bash
sudo systemctl disable --now ario-monitor.service &&
sudo rm -f -- /etc/systemd/system/ario-monitor.service \
  /etc/ario-monitor/telegram.env \
  /usr/local/lib/ario-monitor/ario-monitor.py &&
sudo systemctl daemon-reload
```
