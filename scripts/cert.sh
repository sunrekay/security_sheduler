#!/usr/bin/env bash
# Публичный сертификат edge через Let's Encrypt (certbot в контейнере).
#   cert.sh issue <домен> <email>   первичный выпуск: standalone на :80 (edge должен быть остановлен)
#   cert.sh renew                   продление через webroot edge (без остановки), затем reload nginx
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
LE="$ROOT/deploy/tls/letsencrypt"
mkdir -p "$LE"
install_pair() {
  local domain="$1"
  cp "$LE/live/$domain/fullchain.pem" deploy/tls/public.crt
  cp "$LE/live/$domain/privkey.pem" deploy/tls/public.key
  chmod 600 deploy/tls/public.key
}
case "${1:-}" in
  issue)
    domain="${2:?домен}"; email="${3:?email}"
    docker run --rm -p 80:80 -v "$LE:/etc/letsencrypt" certbot/certbot:v2.11.0 certonly --standalone --non-interactive --agree-tos \
      -m "$email" -d "$domain" --keep-until-expiring
    install_pair "$domain"
    echo "сертификат для $domain установлен в deploy/tls/public.crt"
    ;;
  renew)
    set -a; . ./.env; set +a
    domain="${PUBLIC_ORIGIN#https://}"
    docker run --rm -v "$LE:/etc/letsencrypt" -v "security_sheduler_certbot_www:/var/www/certbot" certbot/certbot:v2.11.0 renew \
      --webroot -w /var/www/certbot --non-interactive --quiet
    install_pair "$domain"
    docker compose --env-file .env -f docker-compose.yaml -f docker-compose.tls.yaml exec -T edge nginx -s reload
    echo "сертификат продлён, nginx перечитал конфигурацию"
    ;;
  *) echo "usage: cert.sh issue <домен> <email> | cert.sh renew" >&2; exit 2 ;;
esac
