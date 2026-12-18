#!/usr/bin/env bash
# Julkaisutarkistus: estää lähdeaineiston, salaisuuksien ja henkilö-/infratietojen
# päätymisen julkiseen repoon. Tarkistaa KOKO git-historian (kaikki haarat ja tagit),
# ei vain nykyisiä tiedostoja.
#
# Käyttö:  scripts/check_public_release.sh            # koko historia
#          scripts/check_public_release.sh --staged   # vain commitoitavaksi lisätyt (pre-commit)
# Paluuarvo 0 = puhdas, 1 = löydöksiä.
#
# Sisäisten lähteiden nimet luetaan paikallisesta data/sources_registry.json:sta
# (linkable:false), joka itse on .gitignoressa.
set -uo pipefail
cd "$(git rev-parse --show-toplevel)"

FAIL=0
hit() { echo "❌ $1"; FAIL=1; }
ok()  { echo "✅ $1"; }

if [[ "${1:-}" == "--staged" ]]; then
  FILES=$(git diff --cached --name-only --diff-filter=ACMR)
  REVS=""
  grep_all() { git grep --cached -nIE "$1" -- $(git diff --cached --name-only --diff-filter=ACMR) 2>/dev/null; }
else
  FILES=$(git rev-list --all | xargs -r -n1 git ls-tree -r --name-only | sort -u)
  REVS=$(git rev-list --all)
  grep_all() { git grep -nIE "$1" $REVS -- 2>/dev/null | sed -E 's/^([0-9a-f]{7})[0-9a-f]+:/\1:/' | sort -u; }
fi

# 1. Kielletyt polut ja tiedostotyypit (missä tahansa commitissa)
BAD_PATHS=$(echo "$FILES" | grep -E '(^|/)\.env($|\.)|^data/(sources|sources_excluded|sources_finlex|processed|vector_store|archive|benchmarks|metrics|feedback)/|^data/sources_registry\.json$|^logs/|\.(pdf|npy|npz|zip|sqlite|db|pem|key|p12)$|aoyl.*\.xml$' | grep -vE '(^|/)\.env\.example$')
[[ -n "$BAD_PATHS" ]] && hit "Kiellettyjä tiedostoja historiassa:"$'\n'"$BAD_PATHS" || ok "Ei lähdeaineistoa, indeksiä, .enviä tai binäärejä"

# 2. Sisäisten lähteiden tiedostonimet tai otsikot sisällössä
REG=data/sources_registry.json
if [[ -f "$REG" ]]; then
  INTERNAL=$(python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print("\n".join(k for k,v in d.items() if isinstance(v,dict) and v.get("linkable") is False))' "$REG")
  if [[ -n "$INTERNAL" ]]; then
    PAT=$(echo "$INTERNAL" | sed -E 's/\.pdf$//; s/[.[\*^$()+?{|]/\\&/g' | paste -sd'|')
    H=$(grep_all "$PAT")
    [[ -n "$H" ]] && hit "Sisäisten lähteiden nimiä sisällössä:"$'\n'"$(echo "$H" | cut -c1-160)" || ok "Ei sisäisten lähteiden nimiä ($(echo "$INTERNAL" | wc -l) tarkistettu)"
  fi
else
  echo "⚠️  $REG puuttuu: sisäisten lähteiden nimiä ei voitu tarkistaa"
fi

# 3. Salaisuudet
H=$(grep_all 'sk-ant-[A-Za-z0-9_-]{10,}|github_pat_[A-Za-z0-9_]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY|eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}|(API_KEY|SECRET|TOKEN|PASSWORD)[A-Z_]*=[^[:space:]<"'"'"'$]{8,}')
[[ -n "$H" ]] && hit "Mahdollisia salaisuuksia:"$'\n'"$(echo "$H" | cut -c1-160)" || ok "Ei salaisuuskuvioita"

# 4. Henkilö- ja infratiedot
H=$(grep_all '\b(192\.168|10\.[0-9]{1,3}|172\.(1[6-9]|2[0-9]|3[01]))\.[0-9]{1,3}\.[0-9]{1,3}\b|\b100\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])\.[0-9]{1,3}\.[0-9]{1,3}\b|\+358[ 0-9]{6,}|\b0(4[0-9]|50)[ -]?[0-9]{3}[ -]?[0-9]{3,4}\b')
[[ -n "$H" ]] && hit "Sisäverkon IP-osoitteita tai puhelinnumeroita:"$'\n'"$(echo "$H" | cut -c1-160)" || ok "Ei sisäverkon IP-osoitteita eikä puhelinnumeroita"

H=$(grep_all '[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}' | grep -vE 'noreply|no-reply|example\.(com|fi|org)|@anthropic\.com|users\.noreply\.github\.com')
[[ -n "$H" ]] && hit "Sähköpostiosoitteita:"$'\n'"$(echo "$H" | cut -c1-160)" || ok "Ei sähköpostiosoitteita"

# 5. Commitien tekijätiedot (vain koko historia -tilassa)
if [[ -n "$REVS" ]]; then
  A=$(git log --all --format='%ae%n%ce' | sort -u | grep -vE 'users\.noreply\.github\.com$|^noreply@')
  [[ -n "$A" ]] && hit "Commitien tekijä-/committer-osoitteet eivät ole noreply:"$'\n'"$A" || ok "Tekijätiedot noreply-muodossa"
  B=$(git log --all --format='%b' | grep -iE '[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[a-z]{2,}' | grep -viE 'noreply')
  [[ -n "$B" ]] && hit "Sähköposteja commit-viesteissä:"$'\n'"$B"
fi

# 6. Isot tiedostot (> 1 Mt)
BIG=$(git rev-list --objects --all | git cat-file --batch-check='%(objecttype) %(objectsize) %(rest)' | awk '$1=="blob" && $2>1048576 {print $2" "$3}')
[[ -n "$BIG" ]] && hit "Yli 1 Mt tiedostoja historiassa:"$'\n'"$BIG" || ok "Ei yli 1 Mt tiedostoja"

echo
[[ $FAIL -eq 0 ]] && echo "TULOS: puhdas ✅" || echo "TULOS: löydöksiä ❌ (korjaa ennen julkaisua; historiasta poisto vaatii git filter-repo -ajon)"
exit $FAIL
