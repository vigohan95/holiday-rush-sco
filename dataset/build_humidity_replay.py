"""Build humidity_LOC-WARE-001.csv: a winter of real hourly weather at the CrunchCo warehouse.

The contest calendar is Nov 20 2026 - Jan 31 2027, so no real readings exist for it yet.
This takes the same window one year earlier from the Open-Meteo historical archive
(no models= given, so Open-Meteo's default best_match source; free, no key; data CC BY 4.0,
see NOTICE.md) for the warehouse coordinates in locations.csv and moves
every timestamp forward 364 days. 364 keeps the weekday: Fri Dec 12 2025 becomes
Fri Dec 11 2026, so a Monday-morning story still lands on a Monday.

    python dataset/build_humidity_replay.py            # rewrites the CSV next to this file
    python dataset/build_humidity_replay.py --proxy http://proxy.example:8080
"""
import argparse, csv, json, os, urllib.request
from datetime import datetime, timedelta

LAT, LON = 40.264070, -76.795410   # LOC-WARE-001, 1500 Sweetwater Rd, Harrisburg PA
SHIFT = timedelta(days=364)
START, END = "2025-11-20", "2026-02-01"   # -> 2026-11-19 .. 2027-01-31 after the shift
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "humidity_LOC-WARE-001.csv")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--proxy")
    a = ap.parse_args()
    url = ("https://archive-api.open-meteo.com/v1/archive?latitude=%s&longitude=%s&start_date=%s&end_date=%s"
           "&hourly=relative_humidity_2m,dew_point_2m,temperature_2m&timezone=UTC" % (LAT, LON, START, END))
    handlers = [urllib.request.ProxyHandler({"https": a.proxy})] if a.proxy else []
    with urllib.request.build_opener(*handlers).open(url, timeout=60) as r:
        h = json.load(r)["hourly"]
    n = 0
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["LocationId", "ObservedAtUtc", "RelativeHumidity", "DewPointC", "TemperatureC", "Source"])
        for t, rh, dp, tc in zip(h["time"], h["relative_humidity_2m"], h["dew_point_2m"], h["temperature_2m"]):
            if rh is None:
                continue
            at = datetime.strptime(t, "%Y-%m-%dT%H:%M") + SHIFT
            w.writerow(["LOC-WARE-001", at.strftime("%Y-%m-%d %H:%M:%S"), rh, dp, tc, "open-meteo-archive " + t[:10]])
            n += 1
    print(f"{n} hourly rows -> {OUT}")


if __name__ == "__main__":
    main()
