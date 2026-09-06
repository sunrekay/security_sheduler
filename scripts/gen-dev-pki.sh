#!/bin/sh
# Dev-PKI: CA + пара на каждую идентичность стека. Имя = DNS в compose, SAN включает localhost.
set -eu
OUT="$(dirname "$0")/../deploy/tls"; mkdir -p "$OUT"; cd "$OUT"
[ -f ca.key ] || openssl req -x509 -newkey rsa:2048 -nodes -days 365 -subj "/CN=security-sheduler-dev-ca" -keyout ca.key -out ca.crt
for name in shifts-api shifts-worker edge; do
  [ -f "$name.crt" ] && continue
  openssl req -newkey rsa:2048 -nodes -subj "/CN=$name" -keyout "$name.key" -out "$name.csr"
  printf "subjectAltName=DNS:%s,DNS:localhost,IP:127.0.0.1\nextendedKeyUsage=serverAuth,clientAuth\n" "$name" > "$name.ext"
  openssl x509 -req -in "$name.csr" -CA ca.crt -CAkey ca.key -CAcreateserial -days 365 -out "$name.crt" -extfile "$name.ext"
  rm -f "$name.csr" "$name.ext"
done
# публичная пара edge: локально — тот же dev-сертификат; на сервере её заменяет Let's Encrypt (make cert)
[ -f public.crt ] || { cp edge.crt public.crt; cp edge.key public.key; }
echo "dev PKI ready in $OUT"
