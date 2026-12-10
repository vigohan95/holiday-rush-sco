#!/bin/sh
# Compile HolidayRush.* into the SC namespace (which also imports the native BI pivots and dashboard),
# build the supplier, humidity, inventory and sales order cubes, turn on Analytics for /csp/sc, publish /holidayrush/api
# and the dashboard at /holidayrush/ui/,
# create the TLS config the weather feed uses, add the hourly weather service to SC's production
# and schedule the fallback task (it stands down while the production service runs).
# Usage: sh setup/install_api.sh [container]   (run from the repo root)
set -e
C=${1:-ce-sco-1}
# a source dir per run, made atomically inside the container: a second install started meanwhile can't
# overwrite what this one compiles, and two hosts or PID namespaces can't land on the same name
S=$(docker exec -u root "$C" mktemp -d /tmp/hr-src-XXXXXXXX)
# The IRIS session reads $S until it prints SRCDONE. If the docker exec client dies first (ssh drop, kill -9)
# that session can still be compiling from it, so the dir is only removed once the session said it is done
# with it, said the lock was busy (it read nothing), or printed INSTEND.
DONE=
cleanup() {
  if [ -n "$DONE" ]; then docker exec -u root "$C" rm -rf "$S" >/dev/null 2>&1 || true
  else echo "kept $S in $C: the IRIS session may still be reading it; remove it once no iris session from this install is left" >&2; fi
}
trap cleanup EXIT
docker cp src/. "$C":"$S"/src
docker cp web/. "$C":"$S"/web
docker cp setup/Installer.cls "$C":"$S"/Installer.cls
docker exec -u root "$C" chown -R 51773:51773 "$S"
# Every line the session prints for the host to act on carries this run's own name, and the host matches whole lines,
# so an error message that happens to contain SRCDONE or INSTEND can't make it delete $S early or call the run good.
N=$(basename "$S")
# The loader's lock: a load_dataset.py run compiles HolidayRush.Loader and writes the 17 tables under it,
# so this install waits for it or stops. Everything that writes shared state (classes, the dashboard files,
# cubes, roles, web apps, task, production) happens while the lock is held.
# The steps themselves are in HolidayRush.Installer (setup/Installer.cls), compiled here under the lock and run in
# one call: a terminal runs each line on its own and goes on past a line that fails to parse, so the session
# here is three lines and the only one that can print "INSTEND <name> ok=1" does so after Run returned 1,
# the lock is let go (in SC, where it was taken) and the session is still in SC. Any line that fails prints
# no INSTEND at all, which the host counts as a failure; halting the session drops the lock either way.
OUT=$(sed -e "s#@SRC@#$S#g" -e "s#@N@#$N#g" <<'X' | docker exec -i "$C" iris session IRIS -U SC
kill got,ok set hrN="@N@" lock +^HolidayRush("loadLock"):5 set got=$test w !,"INSTLOCK=",got," ",hrN,! if 'got { w "a data load holds ^HolidayRush(""loadLock""); run this again when it is done",! h }
set ok=0 if $get(got) { set sc=$system.OBJ.Load("@SRC@/Installer.cls","ck") w "INSTALLER=",sc,! set:sc=1 ok=##class(HolidayRush.Installer).Run("@SRC@",hrN) lock -^HolidayRush("loadLock") } w !,"INSTEND ",hrN," ok=",$select(($namespace="SC")&&($get(ok)=1):1,1:0),!
h
X
) || true
# printf, not echo: echo would turn a literal \n inside one diagnostic line into a line of its own
OUT=$(printf '%s\n' "$OUT" | tr -d '\000\r')
printf '%s\n' "$OUT" | grep -a -q -x -E "SRCDONE=1 $N|INSTLOCK=0 $N|INSTEND $N ok=[01]?" && DONE=1
printf '%s\n' "$OUT" | grep -a -E "ERROR|INSTERR|SCOCUBE |INSTLOCK=|INSTALLER=|holds|missing|SCOCUBES=|LOAD=|WEBDIR=|WEB=|GRANT=|ROLES=|CUBE=|HCUBE=|ICUBE=|SCUBE=|BI=|BIAPP=|PROD=|WEBAPP=|UI=|TLS=|TASK=|INSTEND" || true
# no receipt at all means the session never got to the end (a line that didn't parse, a killed client)
printf '%s\n' "$OUT" | grep -a -q -x -E "INSTEND $N ok=[01]?|INSTLOCK=0 $N" || { echo "install failed: the install session did not finish" >&2; exit 1; }
# a failed step stops the rest, so the first key missing its =1 is where it stopped
for k in INSTLOCK INSTALLER WEBDIR LOAD WEB CUBE HCUBE ICUBE SCUBE BI SCOCUBES ROLES GRANT WEBAPP UI BIAPP TLS TASK PROD; do
  printf '%s\n' "$OUT" | grep -a -q -E "(^|[^A-Z])$k=1([^0-9]|$)" || { echo "install failed at $k" >&2; exit 1; }
done
printf '%s\n' "$OUT" | grep -a -q -x "INSTEND $N ok=1" || { echo "install failed: the session did not finish" >&2; exit 1; }
