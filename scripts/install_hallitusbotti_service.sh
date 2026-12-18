#!/usr/bin/env bash
# Asenna hallitusbotti.service — vaatii root-oikeudet.
# Aja täydellä polulla, esim.:
#   sudo bash /opt/hallitusbotti/scripts/install_hallitusbotti_service.sh
# Palvelun käyttäjä on oletuksena "hallitusbotti"; vaihda tarvittaessa:
#   sudo SERVICE_USER=botti bash /opt/hallitusbotti/scripts/install_hallitusbotti_service.sh
# Projektin polku päätellään tämän skriptin sijainnista.
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Aja root-oikeuksin täydellä polulla:" >&2
  echo "  sudo bash $(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/$(basename "${BASH_SOURCE[0]}")" >&2
  exit 1
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SERVICE_USER="${SERVICE_USER:-hallitusbotti}"
UNIT_SRC="${ROOT}/docs/v5/hallitusbotti.service"
UNIT_DST="/etc/systemd/system/hallitusbotti.service"

if [[ ! -f "${UNIT_SRC}" ]]; then
  echo "Puuttuu: ${UNIT_SRC}" >&2
  exit 1
fi
if ! id -u "${SERVICE_USER}" >/dev/null 2>&1; then
  echo "Käyttäjää ${SERVICE_USER} ei ole. Luo se ensin, esim.: useradd --system --home ${ROOT} ${SERVICE_USER}" >&2
  exit 1
fi

# Pysäytä mahdollinen manuaalinen nohup-instanssi (sama portti)
pkill -f "uvicorn src.main:app --host 127.0.0.1 --port 8808" 2>/dev/null || true
sleep 1

sed -e "s|@ROOT@|${ROOT}|g" -e "s|@USER@|${SERVICE_USER}|g" "${UNIT_SRC}" > "${UNIT_DST}"
chmod 0644 "${UNIT_DST}"
systemctl daemon-reload
systemctl enable hallitusbotti.service
systemctl restart hallitusbotti.service

echo "=== hallitusbotti.service status ==="
systemctl --no-pager status hallitusbotti.service || true

echo
echo "Testaa: curl -s http://127.0.0.1:8808/health"
