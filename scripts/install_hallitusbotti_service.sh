#!/usr/bin/env bash
# Asenna hallitusbotti.service ja kansion valvonta (hallitusbotti-ingest.path/.service)
# — vaatii root-oikeudet.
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
UNITS=(hallitusbotti.service hallitusbotti-ingest.service hallitusbotti-ingest.path)

for unit in "${UNITS[@]}"; do
  if [[ ! -f "${ROOT}/docs/v5/${unit}" ]]; then
    echo "Puuttuu: ${ROOT}/docs/v5/${unit}" >&2
    exit 1
  fi
done
if ! id -u "${SERVICE_USER}" >/dev/null 2>&1; then
  echo "Käyttäjää ${SERVICE_USER} ei ole. Luo se ensin, esim.: useradd --system --home ${ROOT} ${SERVICE_USER}" >&2
  exit 1
fi

# Pysäytä mahdollinen manuaalinen nohup-instanssi (sama portti)
pkill -f "uvicorn src.main:app --host 127.0.0.1 --port 8808" 2>/dev/null || true
sleep 1

# Valvottava kansio on oltava olemassa ennen kuin valvonta käynnistyy.
install -d -o "${SERVICE_USER}" -g "${SERVICE_USER}" "${ROOT}/data/sources"

for unit in "${UNITS[@]}"; do
  sed -e "s|@ROOT@|${ROOT}|g" -e "s|@USER@|${SERVICE_USER}|g" "${ROOT}/docs/v5/${unit}" > "/etc/systemd/system/${unit}"
  chmod 0644 "/etc/systemd/system/${unit}"
done
systemctl daemon-reload
systemctl enable hallitusbotti.service
systemctl restart hallitusbotti.service
systemctl enable --now hallitusbotti-ingest.path

echo "=== hallitusbotti.service status ==="
systemctl --no-pager status hallitusbotti.service || true
echo
echo "=== kansion valvonta (hallitusbotti-ingest.path) ==="
systemctl --no-pager status hallitusbotti-ingest.path || true

echo
echo "Testaa: curl -s http://127.0.0.1:8808/health"
echo "Indeksoinnin loki: journalctl -u hallitusbotti-ingest.service -f"
