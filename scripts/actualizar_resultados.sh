#!/bin/bash
# Resultados y clasificaciones desde este ordenador, no desde GitHub Actions.
#
# Desde el 28-nov-2026 isquad no responde a los servidores de GitHub (todas las
# peticiones de la Action dan "timed out"), pero sí a una conexión normal. Este
# script lo lanza el cron de este ordenador de lunes a viernes (el fin de semana
# suele estar apagado), así que fuerza la pasada aunque no sea fin de semana.
#
# Trabaja en una copia aparte del repo (CLON) para no tocar nunca la carpeta de
# trabajo. articles.db es un binario que también escribe la Action: si el push
# choca, se vuelve a partir de la versión de GitHub y se repite la pasada (es
# rápida, solo se piden las jornadas sin terminar).
set -u
# Todo va dentro de main(): el script se ejecuta desde el propio clon y el
# reset --hard puede reescribirlo a mitad; bash lee la función entera antes.
main() {
CLON=/home/melchor/science/handbolnoticias-resultados
cd "$CLON" || exit 1

for intento in 1 2 3; do
    echo "== $(date '+%F %T') intento $intento"
    if ! git fetch -q origin main || ! git reset -q --hard origin/main; then
        sleep 60
        continue
    fi
    RESULTADOS_FORZAR=1 /usr/bin/python3 -u scripts/results.py || exit 1
    git add -A docs/resultados docs/clasificaciones data/articles.db
    if git diff --cached --quiet; then
        echo "Sin cambios."
        exit 0
    fi
    git -c user.name="HandbolNoticias Bot" \
        -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
        commit -q -m "Resultados y clasificaciones $(date -u +%F)"
    if git push -q origin HEAD:main; then
        echo "Subido."
        exit 0
    fi
    echo "El push ha chocado con otra subida; repito desde la versión de GitHub."
    sleep 30
done
exit 1
}
main "$@"
exit $?
