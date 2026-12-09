---
coverLogos: ["/assets/images/cover-logos/ario.svg"]
date: 2026-09-13
slug: ar-io-gateway-kurulumu
---

# AR.IO Gateway Kurulumu

Bu rehber Ubuntu sunucuda Docker, özel alan adı, wildcard DNS, SSL ve Nginx ile üretime uygun AR.IO Gateway kurulumunu anlatır.

AR.IO, protokol yürütme katmanını AO'dan Solana'ya taşıdı. Gateway hâlâ Arweave verilerini indeksler ve sunar; kayıt, staking, gözlem ve ödül işlemleri artık Solana kullanır.

> Bu topluluk rehberi güncel resmî AR.IO belgelerine dayanır. Üretimde kullanmadan önce resmî belgeleri ve sürüm notlarını kontrol edin.

## Neler Değişti?

- Operatör ve observer kimlikleri Solana Ed25519 adresleridir.
- Protokol durumu AO Compute Unit yerine Solana'dan okunur.
- Gözlemler Solana işlemleri olarak gönderilir.
- Observer işlem ücretleri için SOL tutmalı ve tek bir gateway'e özgü olmalıdır.
- Mainnet minimum operatör stake miktarı 20.000 ARIO'dur.

## Gereksinimler

Minimum: 4 CPU çekirdeği, 4 GB RAM, 500 GB SSD ve kararlı 50 Mbps internet.

Önerilen: 12 CPU çekirdeği, 32 GB RAM, 2 TB SSD ve kararlı 1 Gbps internet.

Yeni sürümlerde Index Sharing varsayılan olarak etkindir. Varsayılan disk bütçesi için en az 64 GiB boş alan bırakın. Eş bağlantıları için TCP/UDP 6881 önerilir ancak zorunlu değildir.

## Ubuntu'yu Hazırlayın

```bash
sudo apt update -y && sudo apt upgrade -y
sudo apt install -y curl openssh-server git certbot nginx sqlite3 build-essential jq dnsutils
sudo systemctl enable --now ssh
sudo ufw allow 22/tcp
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
```

İsteğe bağlı Index Sharing portları:

```bash
sudo ufw allow 6881/tcp
sudo ufw allow 6881/udp
```

## Docker Kurulumu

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

## Node.js ve Yarn Kurulumu

```bash
curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.3/install.sh | bash
source ~/.bashrc
nvm install 20.19.6
nvm use 20.19.6
npm install -g yarn@1.22.22
```

## Solana Kimliğini Oluşturun

Resmî Anza Solana CLI aracını kurup keypair oluşturun:

```bash
sh -c "$(curl -sSfL https://release.anza.xyz/stable/install)"
solana-keygen new --outfile ~/operator-keypair.json
solana-keygen pubkey ~/operator-keypair.json
```

Önerilen basit tek anahtarlı yapıda ekrana yazdırılan açık adresi hem operatör hem observer için kullanın. Observer adresi başka gateway tarafından kullanılmamalıdır. Adrese SOL gönderin; resmî belgeler birkaç aylık işlem için yaklaşık 0,5 SOL bütçe önerir. Keypair, özel anahtar ve seed kelimelerini paylaşmayın.

### Mevcut Gateway Cüzdanlarını Geri Yükleyin

Kayıtlı gateway’i yeniden kuruyorsanız yeni anahtar oluşturma adımını atlayın. Önce node deposunu klonlayın ve komutları depo kökünde çalıştırın. Kayıtlı Solana operatör ve observer adreslerini aynen geri yükleyin. Gateway hâlâ eski AO kimliğini kullanıyorsa aşağıdaki resmî geçiş rehberini izleyin.

JSON yedeğiniz varsa `mkdir -p wallets` ve `install -m 600 /yedek/yolu/operator-keypair.json wallets/operator-keypair.json` komutlarıyla geri yükleyin. Ayrı observer adresi kullandıysanız onun JSON dosyasını da `wallets/observer-keypair.json` olarak geri yükleyin. Bu komutları yeni klonladığınız depoda çalıştırın.

Elinizde yalnızca Base58 biçiminde dışa aktarılmış özel anahtar varsa aşağıdaki Bash fonksiyonu anahtarı ekrana yansıtmadan alır, anahtar çiftini doğrular, mevcut dosyanın üzerine yazmaz ve yalnızca açık adresi gösterir.

```bash
import_gateway_key() (
  set -o pipefail
  umask 077
  mkdir -p wallets
  read -r -s -p "Base58 özel anahtar: " key || exit 1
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
      console.error("İçe aktarma başarısız. Anahtar geçersiz veya hedef dosya yazılamıyor ya da zaten mevcut.");
      process.exitCode = 1;
    }
  ' "$1"
)
npm install --no-save --package-lock=false @solana/web3.js@1 bs58@6
import_gateway_key wallets/operator-keypair.json
```

Ayrı observer için `import_gateway_key wallets/observer-keypair.json` komutunu kendi özel anahtarıyla çalıştırın. Kayıtlı iki adres aynıysa iki rol de operatör dosyasını kullanabilir. Rapor yükleme için ayrı imzacı tanımladıysanız onu da geri yükleyin.

Compose’u başlatmadan önce `solana-keygen pubkey wallets/operator-keypair.json` çıktısını ve ayrı observer varsa `solana-keygen pubkey wallets/observer-keypair.json` çıktısını kayıtlı adreslerle karşılaştırın. `AR_IO_WALLET` ve `OBSERVER_WALLET` için bu adresleri kullanın, `OBSERVER_KEYPAIR_PATH` için ilgili `/app/wallets/` dosyasını belirtin. Aşağıdaki klonlama ve kopyalama adımlarından tamamladıklarınızı atlayın. Mevcut kaydınızı portalda eski operatör adresiyle kontrol edebilirsiniz.

## Node'u Kurun ve Yapılandırın

```bash
cd ~
git clone -b main https://github.com/ar-io/ar-io-node
cd ar-io-node
cp ~/operator-keypair.json wallets/operator-keypair.json
chmod 600 wallets/operator-keypair.json
nano .env
```

Örnek değerlerin tamamını değiştirin:

```env
GRAPHQL_HOST=turbo-gateway.com
GRAPHQL_PORT=443
START_HEIGHT=1000000
RUN_OBSERVER=true
ARNS_ROOT_HOST=gateway.example.com

AR_IO_WALLET=SOLANA_ACIK_ADRESINIZ
OBSERVER_WALLET=SOLANA_ACIK_ADRESINIZ
SOLANA_RPC_URL=OZEL_SOLANA_RPC_ADRESINIZ

SOLANA_KEYPAIR_PATH=/app/wallets/operator-keypair.json
SOLANA_UPLOAD_KEYPAIR_PATH=/app/wallets/operator-keypair.json
ENABLE_EPOCH_CRANKING=false
```

- Üretimde özel Solana RPC kullanın; herkese açık uç nokta hız sınırlamalıdır.
- Yollar container içindedir ve `/app/wallets/` ile başlamalıdır.
- Güncel Docker sürümleri resmî AR.IO mainnet program kimliklerini varsayılan olarak içerir.
- Epoch cranking'i yalnızca operatörün bu işlem ücretlerini ödemesini bilinçli olarak istiyorsanız açın.
- Aynı rol için hem keypair yolu hem satır içi özel anahtar tanımlamayın.

JSON yerine Phantom biçiminde base58 özel anahtar kullanacaksanız keypair yolu değişkenlerini kaldırıp şunları kullanın:

```env
SOLANA_PRIVATE_KEY=BASE58_OZEL_ANAHTARINIZ
OBSERVER_PRIVATE_KEY=BASE58_OZEL_ANAHTARINIZ
SOLANA_UPLOAD_PRIVATE_KEY=BASE58_OZEL_ANAHTARINIZ
```

`.env` ve `wallets/` dizinlerini koruyun; Git'e eklemeyin.

## İsteğe Bağlı Index Sharing Başlangıcı

Release 85+, zincirin güncel ucunu izlerken geçmiş L1 indeks bantlarını indirebilir. `START_HEIGHT` satırını kaldırın, güvendiğiniz yayıncıyı seçin ve ilk normal başlangıçtan önce çalıştırın:

```bash
./tools/index-swarm-setup --subscribe YAYINCI_CUZDAN_ADRESI --l1
```

Önce resmî Index Sharing belgesini okuyun. İlk başlangıçtan önce `--restart` eklemeyin.

## DNS ve Başlatma

İki kaydı da sunucuya yönlendirin:

```text
gateway.example.com   -> SUNUCU_IP
*.gateway.example.com -> SUNUCU_IP
```

```bash
sudo docker compose up -d
sudo docker compose ps
sudo docker compose logs core observer -f -n 100
```

## SSL ve Nginx

```bash
sudo certbot certonly --manual --preferred-challenges dns -d gateway.example.com -d '*.gateway.example.com'
```

Manuel DNS sertifikaları otomatik yenilenmez. Üretimde API tabanlı DNS eklentisi tercih edin.

Certbot durakladığında DNS panelinizde istediği TXT kaydını oluşturun. `gateway.example.com` için tam kayıt adı `_acme-challenge.gateway.example.com` olur. Panel `example.com` kısmını otomatik ekliyorsa `_acme-challenge.gateway` yazın. Değer olarak Certbot’un gösterdiği kodu aynen girin. Aynı çalıştırmada istenen önceki değerleri doğrulama tamamlanana kadar tutun.

```bash
dig +short TXT _acme-challenge.gateway.example.com
```

Beklenen değer göründüğünde Certbot ekranında Enter’a basın. Nginx ayarında Certbot’un gösterdiği sertifika ve özel anahtar yollarını kullanın. Ayrı bir yapılandırma dosyası açın, aşağıdaki örneği yapıştırın ve alan adlarıyla sertifika yollarını değiştirin:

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

## Doğrulama

```bash
curl https://gateway.example.com/3lyxgbgEvqNSvJrTX2J7CfRychUD5KClFhhVLyTPNCQ
curl -s https://gateway.example.com/ar-io/info | jq '{release, wallet, programIds}'
curl -I -H "Host: ardrive.gateway.example.com" https://gateway.example.com/
```

İlk komut `1984` döndürmelidir. Observer raporları şu adreste bulunmalıdır:

```text
https://gateway.example.com/ar-io/observer/reports/current
```

## Ağa Katılma

Node'u çalıştırmak otomatik kayıt yapmaz. DNS, HTTPS, veri erişimi ve observer çalıştıktan sonra `AR_IO_WALLET` ile aynı operatör adresini kullanarak [gateways.ar.io](https://gateways.ar.io) üzerinden kayıt olun.

Mainnet kaydı; herkese açık FQDN, benzersiz observer adresi, gateway properties işlem kimliği, en az 20.000 ARIO operatör stake'i ve ücretler için SOL gerektirir.

`docker compose down -v` kullanmayın; indeks ve önbellek verilerini barındıran volume'ları silebilir.

## Resmî Kaynaklar

- [Kurulum ve Yapılandırma](https://docs.ar.io/build/run-a-gateway/quick-start)
- [Operatörler için Solana Geçişi](https://docs.ar.io/build/run-a-gateway/manage/solana-migration/)
- [Ağa Katılma](https://docs.ar.io/build/run-a-gateway/join-the-network)
- [Resmî ar-io-node deposu](https://github.com/ar-io/ar-io-node)
