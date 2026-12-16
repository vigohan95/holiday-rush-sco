#!/bin/sh
# From a fresh clone to a working app: start SCO Community Edition, load the contest
# data, install HolidayRush, run the checks. Needs docker (with compose), git, python3.
#   sh setup/setup.sh            # everything
#   SKIP_CHECKS=1 sh setup/setup.sh
#   RESET_DATA=1 sh setup/setup.sh   # a load stopped halfway: empty the 17 tables and load again
# Re-running is safe: clones are reused, a completed load is skipped, a partial one stops the script.
set -e
cd "$(dirname "$0")/.."
ROOT=$(pwd)
CE=${CE_DIR:-$ROOT/.sco-ce}
DATA=${DATA_DIR:-$ROOT/.contest-data}
BASE=${BASE:-http://localhost:52773}
IMAGE=containers.intersystems.com/intersystems/supplychainorchestrator-community:2026.1-1.7.3

for t in docker git python3 curl; do command -v $t >/dev/null || { echo "$t is required"; exit 1; }; done

# pinned: the checks below were written against these exact commits
CE_REF=${CE_REF:-6e0119435e209739f59cb325ce68c5f5433b1f76}
DATA_REF=${DATA_REF:-90f15b90705043aab2cd79092db925acc3604a62}
get() {
  [ -d "$2/.git" ] || git clone -q "$1" "$2"
  git -C "$2" cat-file -e "$3^{commit}" 2>/dev/null || git -C "$2" fetch -q origin
  git -C "$2" checkout -q "$3"
}
echo "== SCO Community Edition and contest data"
get https://github.com/intersystems-community/sco-community-setup-example.git "$CE" "$CE_REF"
get https://github.com/isc-chlangle/sc-developer-contest-setup.git "$DATA" "$DATA_REF"
echo "   compose $(git -C "$CE" rev-parse --short HEAD), dataset $(git -C "$DATA" rev-parse --short HEAD)"

# setup/compose.local.yml: web port on 127.0.0.1 only, superserver port not published
# (a function, not a string, so a checkout path with spaces survives)
dc() { docker compose -f "$CE/docker-compose.yml" -f "$ROOT/setup/compose.local.yml" "$@"; }
# !reset/!override need compose 2.24.4+; fail here, before anything is pulled or started
dc config -q || { echo "docker compose 2.24.4 or newer is required"; exit 1; }

# docker creates ./external as root, and IRIS (uid 51773) then can't write its data dir
mkdir -p "$CE/external"
docker image inspect "$IMAGE" >/dev/null 2>&1 || docker pull "$IMAGE"
docker run --rm -u root --entrypoint chown -v "$CE/external":/x "$IMAGE" 51773:51773 /x

dc up -d
C=$(dc ps -q sco)

echo "== Waiting for IRIS"
i=0
# qlist says "running" before logons are enabled; a session that answers is the real signal
until { echo 'w "UP","!"'; echo h; } | docker exec -i "$C" iris session IRIS -U %SYS 2>/dev/null | grep -q 'UP!'; do
  i=$((i+1)); [ $i -gt 120 ] && { echo "IRIS did not come up"; exit 1; }; sleep 5
done
# the image ships with expired passwords, so every REST call is a 401 until this runs
docker exec -i "$C" iris session IRIS -U %SYS >/dev/null <<'X'
do ##class(Security.Users).UnExpireUserPasswords("*")
h
X
# the dir /holidayrush/ui serves; IRIS can't create it under /usr/irissys/csp. Made once, never chowned again,
# so install_api.sh (which fills it under the load lock) writes nothing outside that lock.
docker exec -u root "$C" sh -c '[ -d /usr/irissys/csp/holidayrush ] || install -d -o 51773 -g 51773 /usr/irissys/csp/holidayrush'
i=0
until [ "$(curl -s -o /dev/null -w '%{http_code}' -u superuser:SYS "$BASE/api/SC/scdata/v1/issues")" = 200 ]; do
  i=$((i+1)); [ $i -gt 60 ] && { echo "SCO REST not answering at $BASE"; exit 1; }; sleep 5
done

echo "== Contest data"
# loads only into 17 empty tables; skips a completed load of the same CSVs (sha256 marker in
# IRIS); stops on anything half-loaded. RESET_DATA=1 empties the 17 tables first.
R=; [ "${RESET_DATA:-}" = 1 ] && R=--reset  # exactly 1: RESET_DATA=0 must not empty anything
python3 setup/load_dataset.py --dataset "$DATA/dataset" --container "$C" $R

echo "== HolidayRush classes, cubes, /holidayrush/api and SCO KPIs"
sh setup/install_api.sh "$C"
# over REST, after the installer let go of the load lock: the lock covers the load and the install,
# not this, so don't run two setup.sh against one instance at the same time
python3 setup/kpis.py install --base "$BASE"

if [ -z "$SKIP_CHECKS" ]; then
  echo "== Checks"
  python3 setup/check_api.py --csv "$DATA/dataset/productInventory.csv" --base "$BASE"
  python3 setup/check_supplier.py --dataset "$DATA/dataset" --base "$BASE"
  python3 setup/check_alerts.py --base "$BASE"
  python3 setup/check_humidity.py --dataset "$DATA/dataset" --base "$BASE"
  python3 setup/kpis.py check --dataset "$DATA/dataset" --base "$BASE"
  python3 setup/check_overview.py --dataset "$DATA/dataset" --base "$BASE"
  python3 setup/check_late_orders.py --dataset "$DATA/dataset" --base "$BASE"
  python3 setup/check_stop_groups.py --dataset "$DATA/dataset" --base "$BASE"
  python3 setup/check_roles.py --base "$BASE"
fi
# check_alerts closes what it opens; leave the demo with the alerts a normal run raises
echo "== Supplier alerts at the default target"
curl -sf -X POST -u superuser:SYS "$BASE/holidayrush/api/supplier/alerts?asOf=2026-12-11" |
  python3 -c 'import json,sys; d=json.load(sys.stdin); print("   open supplier issues:", len(d["open"]), [i["uid"] for i in d["open"]])'
# after the alerts, so the BI issues widget is checked with the 6 issues a judge will see
[ -n "$SKIP_CHECKS" ] || python3 setup/check_bi.py --dataset "$DATA/dataset" --base "$BASE" --supplier-issues
echo
echo "Ready: dashboard $BASE/holidayrush/ui/dashboard.html, API $BASE/holidayrush/api/
  IRIS BI dashboard (superuser): $BASE/csp/sc/_DeepSee.UserPortal.DashboardViewer.zen?DASHBOARD=HolidayRush/Warehouse%20LOC-WARE-001.dashboard
  users: sam / holiday (read-only REST), ops / holiday (can run alerts), superuser / SYS (admin). Change them before sharing the machine."
