# Clean-machine setup: what broke and the fix

Measured 2026-12-03 on Ubuntu 24.04 (WSL2), Docker 29.9.2, image
`containers.intersystems.com/intersystems/supplychainorchestrator-community:2026.1-1.7.3`
(pull took 11 min), official `sco-community-setup-example` compose.

1. `docker compose up` as-is: IRIS exits with `Cannot create target: /external/dur/`.
   Docker creates `./external` as root; IRIS runs as irisowner (uid 51773).
   Fix, on a new empty `external` before the first `up` (a plain user can't chown, so run it as root in the image):

       mkdir -p external &&
       docker run --rm -u root --entrypoint chown -v "$PWD/external":/x \
         containers.intersystems.com/intersystems/supplychainorchestrator-community:2026.1-1.7.3 51773:51773 /x

   Our setup script has to do this, judges start from a fresh clone.
2. REST returns 401 for `superuser:SYS` and `_SYSTEM:SYS`: the shipped passwords are expired.
   Fix: in `%SYS`, `##class(Security.Users).UnExpireUserPasswords("*")`. After that
   `GET /api/SC/scdata/v1/issues` is 200.
3. The contest CSV headers are not SC_Data column names. `load_dataset.py` maps every
   file explicitly and loads in foreign-key order with `LOAD DATA`. Result: 17 tables,
   30,938 rows, every table count equals its CSV row count, 15 s.
4. Cross-check against the pure-Python lot rule (as-of 2026-12-11, exclude lots expiring
   through day 21): SQL gives PART006 -> lot expiring 2027-01-10 12:46, 57 shippable lots
   over 16 SKUs. Same as the Python prototype.

Open question for the README: `DeliveryDate` is loaded into both `actualTimeOfArrival`
and `deliveredDateTime`; check which one SCO's own on-time logic reads before building
the supplier KPI cube.

## Task 2 REST (2026-12-03)

`src/HolidayRush/LotApi.cls` (%CSP.REST), installed by `sh setup/install_api.sh` into SC and
published at `/holidayrush/api` (password auth). `GET /lot/next?item=&asOf=&location=` and
`GET /lot/plan?asOf=`. When nothing ships it says why (no lots / out of stock / all inside the
21-day window). `setup/check_api.py` compares the API with the Python rule for every SKU over
22 as-of dates, including the day-21/day-22 edge for the six earliest lots: 0 mismatches.
Edge check: PART015's earliest lot is picked 22 days before expiry and skipped at 21.

## Task 1 supplier KPI (2026-12-03)

What SCO already ships: `SupplyShipmentCube` has an `actualVsCommittedDelivery` level that
calls a load OnTime when it lands within 8 hours of `committedTimeOfArrival` (Early < -8h,
Late > 8h). The Business KPI API (`POST /api/SC/scbi/v1/kpi/definitions`, `valueType` is
required and must be `raw` or `percentage`) works on it: base = Delivered, condition = Late
gives 673 / 1667, the same as our numbers. Two things make it a poor fit for Sam as is:

1. In-transit loads get the server clock as their arrival (`getHoursLateWithDefaultActual`),
   so on any day other than 12-11 the "late" count drifts. The organizers said 12-11 is today.
2. Turning on `issueKpi` and posting `/kpiissues` opened 673 issues, one per late shipment,
   not one per supplier. `kpiDimensions` and query params did not split `/kpi/values` by
   supplier either. (Test KPI and its issues deleted afterwards.)

So: `HolidayRush.SupplierKpi` judges every load against an explicit as-of date (same 8 h band),
`HolidayRush.SupplierDeliveryCube` ([HolidayRushSupplierDelivery]) exposes OnTimeRate (AVG of
a 1/0 flag, empty until delivered), DaysLate, WorstDaysLate by supplier type/supplier,
delivery status, promised month/week/day and carrier, and `GET /holidayrush/api/supplier/scorecard?asOf=`
returns per supplier: delivered, on time, on-time %, last-14-days on-time %, average and worst
days late, overdue in transit, and the purchase orders (count and value) that rode on a late
or overdue load.

Check: `python3 setup/check_supplier.py --dataset <csv dir>` compares the API with
`supplier_kpi.py` (CSV only) for 5 as-of dates x 6 suppliers x 9 fields: 0 mismatches.
The cube agrees on 12-11: Late 673, OnTime 994, Overdue 22, OnTrack 88; North Pole
Confections worst at 55.6%. Rounding is half-up on both sides.

## Supplier alerts: one issue per supplier (2026-12-03)

`HolidayRush.SupplierAlerts` runs off the scorecard. A supplier under the on-time target
(default 80%) or with loads overdue in transit gets one open issue in `SC_Data.Issue`
(`triggerType=KPI`, `triggerObjectId=HolidayRushSupplierOnTime`, `impactedObjectType=Supplier`,
the link the Workbench and Issue Management group KPI issues by). Later runs refresh it;
once the supplier is back within target it is closed with `resolutionType=noLongerValid`
and a note. `POST /holidayrush/api/supplier/alerts?asOf=&threshold=&overdueMin=` runs it,
`GET /holidayrush/api/supplier/alerts` lists what is open.

Constraints found the hard way: `description` is capped at 128 characters (the full card
goes in `issueData`, 512); `recordCreatedTime`/`lastUpdatedTime` are server-maintained and
can't be set; `resolutionType` only takes manual, bpl or noLongerValid; the scdata
issues API checks the impacted Supplier exists. Severity uses SCO's scale, 1 = most
critical: under 60% is 2, under 70% is 3, else 4; urgency is 2 with 3+ loads overdue.

`setup/check_alerts.py`: 12-11 at 80% opens 6 issues for 673 late loads (SCO's stock KPI
opens 673), a second run opens 0 and refreshes 6, a 58% target closes the 3 suppliers above
it with a note, a bad threshold is a 400. All passed.

## One-command setup (2026-12-03)

`sh setup/setup.sh` from a fresh clone: clones the CE compose and the contest data,
chowns `external` with the SCO image itself (no sudo), starts it, waits for IRIS, unexpires
the passwords, loads the CSVs only if the tables are empty, installs the classes, then runs
the three checks. Tried in an empty directory with the image already pulled: everything
passed (lots 22 dates 0 mismatches, suppliers 0 mismatches, alerts all passed). A second
run skips the data and passes again. `install_api.sh` now fails if any of LOAD/CUBE/WEBAPP
did not return 1 (a compile error used to slip through). The official compose names its
gateway container `webgateway`, so an older SCO install on the same machine has to be
removed first.

## Task 3 humidity alerts (2026-12-04)

Sources. Live: api.weather.gov (US National Weather Service; free, no key, needs a
User-Agent). For the coordinates on SC_Data.Location `LOC-WARE-001` it resolves grid
CTP/109,38 and station KCXY (Harrisburg Capital City Airport, a few km away), then stores
72 recent observations and 156 hourly forecast hours. api.open-meteo.com's forecast endpoint
timed out from our network, so it is not the live source; its archive endpoint worked and
builds the replay set. Replay: `dataset/humidity_LOC-WARE-001.csv`, 1,776 hours (Open-Meteo best_match, CC BY 4.0, see dataset/NOTICE.md)
for the warehouse coordinates, Nov 20 2025 - Feb 1 2026, moved +364 days so
weekdays match the contest calendar (`dataset/build_humidity_replay.py` rebuilds it).

Live and replay rows are kept apart by `Feed` (part of the unique key) and raise issues
under different triggers (HolidayRushHumidity / HolidayRushHumidityReplay). The replay
calendar overlaps real dates; before the split, the first live fetch overwrote 7 replay rows.

Why the default rule is not "outdoor RH is high": outdoor RH >= 85% for 3+ hours happened
32 times in the ten replay weeks. Converting the outdoor dew point to the RH it reaches in a
10 C drafty zone and alerting at 70% for 3+ hours gives 6 spells
(largest: Fri Dec 18, 12 h, peak 100%). basis=outdoor is kept as an option.

Checked by `setup/check_humidity.py` against `humidity.py` (CSV only): 584 as-of hours on
the zone basis and 718 on the outdoor basis, 0 mismatches in episode start/end/hours/peak/
lead time; never more than one open issue; same hour twice refreshes; a quiet hour closes
with a note; soft-goods units 63,351 on 12-16 match the CSVs; 6 bad-parameter cases are 400.
First live run (2026-12-04 05:39 UTC): forecast spell from 12-04 09:00 EST, 44 h, peak 100%,
issue opened 9 h ahead with 73,532 soft-goods units on hand.

Gotchas: GROUP BY returns SQLUPPER values ("COOKIES"), use %EXACT; a postconditional
(`continue:...`) cannot contain spaces; QUIT with an argument is not allowed inside
try/catch; %SYS.Task rows are created from %SYS. Behind a proxy set
`^HolidayRush("proxy")="host:port"` in SC.

## Both measures in SCO's own KPI list (2026-12-04)

Correction to the Task 1 note above: `/kpi/values/<name>` does split by dimension, it just
needs `?expandDimension=<kpiDimensions name>`; plain filter params (`?supplierType=strategic`)
are ignored. Two other things the API doesn't say: `baseConditions` and `kpiConditions` are
JSON arrays of MDX strings (a bare string gets "Invalid JSON input", the real error is
`#9406 ... kpiConditions` and only shows when you call `KpiApiImpl` from a terminal), and
`valueType: percentage` returns a rounded integer `value` with the exact counts in
`details.rawValue / baseValue`.

So both measures are now registered as SCO Business KPIs from `setup/kpis/*.json` by
`python3 setup/kpis.py install`, pointing at our cubes instead of SCO's stock ones:

- `HolidayRushSupplierOnTime` on `HolidayRushSupplierDelivery`: OnTime / (OnTime + Late),
  as of the snapshot; expand by supplier, supplier type, carrier or promised week.
- `HolidayRushDampHours` on the new `HolidayRushHumidity` cube (`HolidayRush.HumidityCube`,
  one row per reading, Band = Damp when the zone RH is 70% or more, same rule as the alert):
  damp hours / hours; expand by feed, observed/forecast, week or day. The cube is rebuilt
  after every NWS fetch and CSV load (`HumidityCube.Refresh`, full build, ~2k rows).

`python3 setup/kpis.py check --dataset <csv dir>`: both KPIs listed by SCO; on-time counts for
all suppliers (994 / 1667) and each of the six match `supplier_kpi.py`; replay damp hours
93 / 1776 match `humidity.py`. Passed, also right after `check_humidity.py` reloads the replay
set. Live feed at the time: 79 damp of 228 readings (observed and forecast both count, so
an hour with both is in there twice; expand by kind to separate them).

## Weather feed as a production item (2026-12-04)

The contest brief names Data Integration, so the hourly NWS pull now runs as an
Interoperability business service, not only as a Task Manager job. SC is already an
interoperability namespace and SCO's own `SC.Core.BP.SCDefaultProduction` is running there
(it is also the auto-start production). A namespace runs one production at a time, so a
separate `HolidayRush.Production` would mean stopping SCO's queues. Instead
`HolidayRush.Interop.Install.Production()` adds three items to SCO's production (category
HolidayRush), skipping any that already exist, saves the class and calls UpdateProduction:

- `HolidayRush Weather Service` (Ens.InboundAdapter, CallInterval 3600; fires once on start)
- `HolidayRush NWS Weather` (business operation, calls `HumidityFeed.FetchNWS`, cube rebuild)
- `HolidayRush Humidity Alerts` (business operation, calls `HumidityAlerts.Run` on the live feed)

The service only asks for the alert run if the pull worked, so a network failure leaves the
open issue as it was instead of re-judging on stale readings. The error shows up in the Event
Log on both the operation and the service and the response header is flagged as an error.

`HumidityTask` stays scheduled but stands down while the service is enabled in a running
production (it records "skipped" in `^HolidayRush("humidity","lastRun")`). Without that, both
would pull every hour. If someone stops the production, the task picks the feed back up.

install_api.sh adds the items after creating the TLS config: the service fires as soon as it
starts, and before the TLS config exists that first pull fails. An SCO upgrade that rewrites
its production class drops our items; re-running install_api.sh puts them back.

Checked in the container: one tick gave four message headers (FetchRequest, FetchResponse
KCXY CTP/109,38 72 observed 156 forecast, AlertRequest, AlertResponse refreshed 1, spell
from 12-04 14:00 UTC, 45 h, peak 100%). A bad location sent through the service gave ERROR
#5001 in the Event Log for both items and no alert call. The task, run by hand, skipped.

From zero: `setup.sh` in an empty directory installed it, the service's first tick stored 228
new readings and all five checks passed; after `docker restart` the items came back with
SCO's auto-start production and pulled again. That run also exposed a race in setup.sh:
`iris qlist` says "running" before logons are enabled, so the password-unexpire session could
hit a half-started instance (exit 239). It now waits until a terminal session answers.

## Task 4 dashboard (2026-12-04)

`GET /holidayrush/api/overview` returns what the page draws; `web/dashboard.html` is copied to
`/usr/irissys/csp/holidayrush/` and served by a second web app, `/holidayrush/ui`, with no login,
because it is static and holds no data. It asks for the SCO user and sends it as a Basic header.
Why not serve it from `/holidayrush/api`: an unauthenticated request there gets a bare 401 with no
`WWW-Authenticate` header, so a browser never shows a login prompt and the page can't load.

The three KPI tiles come from `SC.Core.API.KPI.KpiApiImpl.GetKpiValue`, the code behind
`/api/SC/scbi/v1/kpi/values`. Two surprises: it reads `expandDimension` from `%request`, so
`Overview.Kpi` gives it a private `%request`; and it writes a dump of `%request` to the current
device, which landed in our JSON response. Output goes to /dev/null for the duration of the call.

New KPI `HolidayRushExpiringLots` on the `HolidayRushInventory` cube (`HolidayRush.InventoryCube`,
one row per lot, Shelf = Shippable / Within21Days / Expired / OutOfStock as of the snapshot):
62 of 119 in-stock lots on 12-11. Late sales orders = Open or PartialShip with committed ship date
before the as-of day: 93, $8,673.27. `check_overview.py` recomputes both, the shelf counts and
units, the on-time KPI and revenue per product from the CSVs: all equal.

Environment: after WSL restarted, the gateway container couldn't reach `sco:1972` ("host
unreachable" in the CSP log, every URL hung). `systemctl restart docker` and `compose up -d` fixed it.

## Loader lock, fingerprint, reset (2026-12-05)

The whole load now runs in one IRIS session holding `LOCK ^HolidayRush("loadLock")`. Killing the
Python script mid-load doesn't stop that session: in the test it finished all 17 tables and wrote
the marker on its own, and the next run found a complete load. With another session holding the
lock, a plain run and a reset both exit 3 and change nothing.

SCO 1.7.3 has 27 foreign keys from other tables into the 17 (MfgOrder, ProductSupplier, SLA,
ShippingCost, the cube fact tables, ...), all NO ACTION. They are not enforced on DELETE: with a
ProductSupplier row pointing at PROD001, `DELETE FROM SC_Data.Product` still succeeded and left
the row dangling. So a reset is refused while any of those tables (cube facts aside) has rows.

## Loader as a compiled class (2026-12-05, r6)

The locked part used to be terminal lines piped into `iris session`. A terminal runs each line
on its own and carries on after one that errors, so a failed rollback or a line that didn't parse
could still be followed by the marker. It's now `HolidayRush.Loader.Load`, copied into the stage
dir and compiled by the loader itself (the load runs before install_api.sh compiles the rest).
Every COUNT checks SQLCODE and `%Next`, any error goes to one catch that rolls back, and the
marker is written only after all 17 tables are counted again with `$TLEVEL=0`. Python goes by
the return code (0 marked, 10 already loaded, 2 partial, 3 busy, 4 refused, 5 rolled back).

Rollback checked for real: another session held a row lock on an unshipped SalesOrderLine, the
reset deleted SalesShipmentLine (6,625) and SalesShipment (4,204), then SalesOrderLine timed out
(SQLCODE -110). A second session read back all 30,938 rows, the deleted line, the marker and
`$TLEVEL=0`. Holding a lock on a parent row instead makes the first child DELETE fail: SCO takes
a shared lock on the referenced row (SQLCODE -114), so the FKs are checked for locks even though
they aren't enforced against dangling rows.

SCO's own cubes after a reset (measured on 1.7.3). The source classes are DSTIME=AUTO, so
the deletes and inserts are queued, and SC_MasterTask (every minute) applies them. Right after
`load_dataset.py --reset` the stock cubes are wrong: SalesOrderCube had 0 facts and all 120
ProductInventoryCube facts pointed at RowIDs that no longer exist. 90 seconds later they matched
the new data (a changed order value and inventory quantity both showed). install_api.sh now builds
the five stock cubes on the 17 tables under the load lock, so they are right when setup ends.
Before that, an instance set up by hand had SalesOrderLineCube at 5,661 facts against 7,161 lines.

## Installer as a compiled class (2026-12-05, r11)

install_api.sh had the same terminal-line problem the loader had: each line in its own try catches a
runtime error, but a line that fails to parse is skipped whole, so `ok` could stay 1 from the line before,
and a bare `zn` that failed left the next line in the wrong namespace. The steps now live in
`HolidayRush.Installer.Run` (setup/Installer.cls, kept out of src/ so LoadDir doesn't recompile the class
that is running it). The session is three lines: take the lock; compile the installer and call Run, let the
lock go and print `INSTEND <run> ok=1` only if Run returned 1 and the session is back in SC; halt. Any line
that fails prints no INSTEND and the host fails. The %SYS steps switch with `new $namespace`, so a throw
anywhere still lands back in SC.

## IPM module from a clone (2026-12-12)

Before the package was in the community registry, we loaded it from a clone: `zpm "load"` on a directory that holds `module.xml` and `src/`. Use a new, empty directory in the container; copying into an old one can leave stale files. Get `C` and do the IPM setup as in [Supplier risk as an IPM module](https://github.com/vigohan95/holiday-rush-sco#supplier-risk-as-an-ipm-module) in the README: the mapping check and the IPM installer. Stop after the installer succeeds, before the registry install command, and type `halt` to get back to the same shell. If IPM already works in `SC`, skip the mapping check and the installer. Then, from the root of this repository, with the same `C` (`mkdir` fails if the directory is already there; pick a new name then):

```sh
docker exec "$C" mkdir /tmp/holiday-rush &&
docker cp module.xml "$C":/tmp/holiday-rush/ &&
docker cp src "$C":/tmp/holiday-rush/ &&
docker exec -it "$C" iris session IRIS -U SC
```

```objectscript
zpm "load /tmp/holiday-rush"
```

On two fresh instances, after loading the contest data, that gave the same 6, 6 and 79 as the registry install. Without the mapping fix the installer stopped with #5770 and nothing loaded.
