---
coverLogos: ["/assets/images/cover-logos/ario.svg"]
slug: ar-io-gateway-telegram-monitoring-bot-installation-guide
date: 2026-12-09
title: "AR.IO Gateway Telegram Monitoring Bot Installation Guide"
description: "Monitor AR.IO Gateway health, Arweave block height, and TLS certificate expiry from Telegram on an Ubuntu VPS."
---

# AR.IO Gateway Telegram Monitoring Bot Installation Guide

This guide sets up Telegram monitoring for an AR.IO Gateway on an Ubuntu VPS, including gateway health, Arweave block height, and TLS certificate expiry.

## Before you start

- Have your gateway’s HTTPS address ready.
- Have the API token from `@BotFather` ready. You can reuse an existing bot. Enter the token only at the hidden prompt on your server.
- Installation requires `sudo` access.

## Download and run the installer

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

## Pair the Telegram bot

1. Choose **Türkçe** or **English**.
2. Enter the BotFather token and your gateway URL (`https://ario.example.com`).
3. If Cloudflare proxies your gateway and Nginx listens on port 443 on the same server, enter `127.0.0.1` as the optional origin host.
4. Choose an automatic report interval: 30 minutes, 1 hour, 3 hours, 12 hours, or 24 hours. The default is 24 hours.
5. Send the one-time `/start CODE` shown by the installer to your bot in a private chat. The script detects the Chat ID and sends the first status message.
6. The installer enables `ario-monitor.service`. Send `/status` or `/durum` in Telegram to check it.

## Status and logs

```bash
systemctl status ario-monitor.service --no-pager
sudo journalctl -u ario-monitor.service -n 50 --no-pager
```

The bot reads the Arweave network block height from `/height`. Local indexing progress is a separate metric. The bot sends alerts when the gateway health check fails or TLS validation fails. The default certificate expiry warning threshold is 14 days.

## Uninstall the Telegram monitor

These commands stop the monitor, disable automatic startup, and remove the saved Telegram configuration. Your bot account remains in Telegram.

```bash
sudo systemctl disable --now ario-monitor.service &&
sudo rm -f -- /etc/systemd/system/ario-monitor.service \
  /etc/ario-monitor/telegram.env \
  /usr/local/lib/ario-monitor/ario-monitor.py &&
sudo systemctl daemon-reload
```
