---
coverLogos: ["/assets/images/cover-logos/ario.svg"]
date: 2026-09-13
slug: ar-io-gateway-installation
---

# AR.IO Gateway Installation

This guide installs a production AR.IO Gateway on Ubuntu with Docker, a custom domain, wildcard DNS, SSL and Nginx.

AR.IO has moved protocol execution from AO to Solana. Gateways still index and serve Arweave data, while registration, staking, observations and rewards now use Solana.

> This community guide follows the current official AR.IO documentation. Check the official docs and release notes before production use.

## What Changed?

- Operator and observer identities are Solana Ed25519 addresses.
- Protocol state is read from Solana instead of AO Compute Units.
- Observations are submitted as Solana transactions.
- The observer needs SOL for transaction fees and must be unique to one gateway.
- The mainnet minimum operator stake is 20,000 ARIO.

## Requirements

Minimum: 4 CPU cores, 4 GB RAM, 500 GB SSD and stable 50 Mbps internet.

Recommended: 12 CPU cores, 32 GB RAM, 2 TB SSD and stable 1 Gbps internet.

Recent releases enable Index Sharing by default. Keep at least 64 GiB free for its default disk budget. TCP/UDP port 6881 is recommended for peer connectivity, but is not required.

## Prepare Ubuntu

```bash
sudo apt update -y && sudo apt upgrade -y
sudo apt install -y curl openssh-server git certbot nginx sqlite3 build-essential jq dnsutils
sudo systemctl enable --now ssh
sudo ufw allow 22/tcp
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
```

Optional Index Sharing ports:

```bash
sudo ufw allow 6881/tcp
sudo ufw allow 6881/udp
```

## Install Docker

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
docker --version
docker compose version
```

## Install Node.js and Yarn

```bash
curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.3/install.sh | bash
source ~/.bashrc
nvm install 20.19.6
nvm use 20.19.6
npm install -g yarn@1.22.22
```

## Create the Solana Identity

Install the official Anza Solana CLI and create a keypair:

```bash
sh -c "$(curl -sSfL https://release.anza.xyz/stable/install)"
solana-keygen new --outfile ~/operator-keypair.json
solana-keygen pubkey ~/operator-keypair.json
```

Use the printed public key for both operator and observer in the recommended simple single-key setup. The observer address must not be used by another gateway. Fund it with SOL; official docs recommend budgeting about 0.5 SOL for several months of activity. Never share the keypair, private key or seed phrase.

### Restore an Existing Gateway’s Wallets

If you are rebuilding a registered gateway, skip key generation and clone the node repository first. Work from its root. Restore the same registered Solana operator and observer addresses. If the gateway still uses its pre-Solana AO identity, follow the official migration guide linked below.

If you have JSON backups, restore each file with `mkdir -p wallets` and `install -m 600 /path/to/backup/operator-keypair.json wallets/operator-keypair.json`. Restore the observer’s own JSON file as `wallets/observer-keypair.json` if it used a separate address. Use these commands in a fresh checkout.

If you only have a Base58 private-key export, the Bash function below prompts without echoing the secret, validates the keypair, refuses to overwrite an existing file and prints only the public address.

```bash
import_gateway_key() (
  set -o pipefail
  umask 077
  mkdir -p wallets
  read -r -s -p "Base58 private key: " key || exit 1
  printf '\n' >&2
  printf '%s\n' "$key" | node --input-type=module -e '
    import bs58 from "bs58";
    import { Keypair } from "@solana/web3.js";
    import { readFileSync, writeFileSync } from "node:fs";
    try {
      const bytes = bs58.decode(readFileSync(0, "utf8").trim());
      const wallet = Keypair.fromSecretKey(bytes);
      writeFileSync(process.argv[1], JSON.stringify(Array.from(bytes)),
        { flag: "wx", mode: 0o600 });
      console.log(wallet.publicKey.toBase58());
    } catch {
      console.error("Import failed: invalid key or output file unavailable/already exists.");
      process.exitCode = 1;
    }
  ' "$1"
)
npm install --no-save --package-lock=false @solana/web3.js@1 bs58@6
import_gateway_key wallets/operator-keypair.json
```

For a separate observer, run `import_gateway_key wallets/observer-keypair.json` with its own secret. If both registered addresses are identical, reference the operator file for both roles. Keep your existing report-upload signer if it was configured separately.

Before starting Compose, compare `solana-keygen pubkey wallets/operator-keypair.json` and, for a separate observer, `solana-keygen pubkey wallets/observer-keypair.json` with the registered addresses. Set `AR_IO_WALLET` and `OBSERVER_WALLET` to those addresses, and set `OBSERVER_KEYPAIR_PATH` to the matching `/app/wallets/` file. Skip the clone and copy commands below that you already completed. An existing registration can be checked in the portal using the original operator address.

## Install and Configure the Node

```bash
cd ~
git clone -b main https://github.com/ar-io/ar-io-node
cd ar-io-node
cp ~/operator-keypair.json wallets/operator-keypair.json
chmod 600 wallets/operator-keypair.json
nano .env
```

Add the following and replace all placeholders:

```env
GRAPHQL_HOST=turbo-gateway.com
GRAPHQL_PORT=443
START_HEIGHT=1000000
RUN_OBSERVER=true
ARNS_ROOT_HOST=gateway.example.com

AR_IO_WALLET=YOUR_SOLANA_PUBLIC_KEY
OBSERVER_WALLET=YOUR_SOLANA_PUBLIC_KEY
SOLANA_RPC_URL=YOUR_DEDICATED_SOLANA_RPC_URL

SOLANA_KEYPAIR_PATH=/app/wallets/operator-keypair.json
SOLANA_UPLOAD_KEYPAIR_PATH=/app/wallets/operator-keypair.json
ENABLE_EPOCH_CRANKING=false
```

- Use a dedicated Solana RPC in production; the public endpoint is rate-limited.
- Paths are inside the container and must start with `/app/wallets/`.
- Current Docker releases already default to the canonical AR.IO mainnet program IDs.
- Enable epoch cranking only if you intentionally want the operator to pay those transaction fees.
- Never configure both a keypair path and an inline private key for the same role.

For a Phantom-style base58 secret instead of a JSON file, remove the keypair path variables and use:

```env
SOLANA_PRIVATE_KEY=YOUR_BASE58_PRIVATE_KEY
OBSERVER_PRIVATE_KEY=YOUR_BASE58_PRIVATE_KEY
SOLANA_UPLOAD_PRIVATE_KEY=YOUR_BASE58_PRIVATE_KEY
```

Protect `.env` and `wallets/`; never commit them to Git.

## Optional Index Sharing Bootstrap

Release 85+ can follow the chain tip and download historical L1 index bands. Remove `START_HEIGHT`, choose a trusted publisher, and run this before the first normal start:

```bash
./tools/index-swarm-setup --subscribe PUBLISHER_WALLET --l1
```

Read the official Index Sharing documentation first. Do not add `--restart` before the gateway's initial start.

## DNS and Start

Point both records to the server:

```text
gateway.example.com   -> SERVER_IP
*.gateway.example.com -> SERVER_IP
```

Then start the gateway:

```bash
sudo docker compose up -d
sudo docker compose ps
sudo docker compose logs core observer -f -n 100
```

## SSL and Nginx

```bash
sudo certbot certonly --manual --preferred-challenges dns -d gateway.example.com -d '*.gateway.example.com'
```

Manual DNS certificates do not renew automatically. Prefer an API-based DNS plugin in production.

When Certbot pauses, create the TXT record it requests in your DNS panel. For `gateway.example.com`, the full record name is `_acme-challenge.gateway.example.com`. If the panel appends `example.com` automatically, enter `_acme-challenge.gateway`. Use the exact token Certbot prints as the value. Keep any earlier token from the same run until validation completes.

```bash
dig +short TXT _acme-challenge.gateway.example.com
```

Press Enter in Certbot once the expected token appears. Use the certificate and private-key paths printed by Certbot in the Nginx configuration. Open a separate configuration file, paste the example below, and replace the hostnames and certificate paths:

```bash
sudo nano /etc/nginx/conf.d/ar-io-gateway.conf
```

```nginx
server {
    listen 80;
    listen [::]:80;
    server_name gateway.example.com *.gateway.example.com;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl;
    listen [::]:443 ssl;
    server_name gateway.example.com *.gateway.example.com;
    ssl_certificate /etc/letsencrypt/live/gateway.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/gateway.example.com/privkey.pem;

    location / {
        proxy_pass http://localhost:3000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_http_version 1.1;
        proxy_set_header X-AR-IO-Origin $http_x_ar_io_origin;
        proxy_set_header X-AR-IO-Origin-Node-Release $http_x_ar_io_origin_node_release;
        proxy_set_header X-AR-IO-Hops $http_x_ar_io_hops;
    }
}
```

```bash
sudo nginx -t && sudo systemctl reload nginx
```

## Verify

```bash
curl https://gateway.example.com/3lyxgbgEvqNSvJrTX2J7CfRychUD5KClFhhVLyTPNCQ
curl -s https://gateway.example.com/ar-io/info | jq '{release, wallet, programIds}'
curl -I -H "Host: ardrive.gateway.example.com" https://gateway.example.com/
```

The first command should return `1984`. Observer reports should be available at:

```text
https://gateway.example.com/ar-io/observer/reports/current
```

## Join the Network

Running the node does not register it. After DNS, HTTPS, data retrieval and the observer work, register at [gateways.ar.io](https://gateways.ar.io) with the same operator address used for `AR_IO_WALLET`.

Mainnet registration requires the public FQDN, unique observer address, gateway properties transaction ID, at least 20,000 ARIO operator stake and SOL for fees.

Avoid `docker compose down -v`; it can delete volumes containing indexes and cached data.

## Official Sources

- [Installation & Setup](https://docs.ar.io/build/run-a-gateway/quick-start)
- [Solana Migration for Operators](https://docs.ar.io/build/run-a-gateway/manage/solana-migration/)
- [Join the Network](https://docs.ar.io/build/run-a-gateway/join-the-network)
- [Official ar-io-node repository](https://github.com/ar-io/ar-io-node)
