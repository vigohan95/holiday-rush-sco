"""Check two saved /overview responses against the failed reply ID from Visual Trace."""

import argparse
import json
from pathlib import Path


def read_pull(snapshot, name):
    try:
        pull = snapshot["weather"][name]
        header = pull["header"]
    except (KeyError, TypeError):
        raise ValueError(f"{name} has no reply header") from None
    if type(header) is not int or header <= 0:
        raise ValueError(f"{name} has no valid reply header")
    return pull


def check_failure(before, after, failed_header, location):
    baseline = read_pull(before, "lastPull")
    good_before = read_pull(before, "lastGoodPull")
    latest = read_pull(after, "lastPull")
    good_after = read_pull(after, "lastGoodPull")

    if latest["header"] != failed_header or failed_header <= baseline["header"]:
        raise ValueError("lastPull did not advance to the reply from Visual Trace")
    if latest.get("ok") != 0:
        raise ValueError("lastPull did not report a failed reply")
    if f"no coordinates on Location {location}" not in str(latest.get("error", "")):
        raise ValueError("lastPull did not report the expected location error")
    if good_before.get("ok") != 1 or good_after.get("ok") != 1:
        raise ValueError("lastGoodPull must report a successful reply in both snapshots")
    if good_before["header"] != good_after["header"]:
        raise ValueError("lastGoodPull changed after the failed reply")
    if good_after["header"] >= failed_header:
        raise ValueError("lastGoodPull must precede the failed reply")
    return latest["header"], good_after["header"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--failed-header", type=int, required=True)
    parser.add_argument("--location", required=True)
    args = parser.parse_args()
    try:
        before = json.loads(args.before.read_text(encoding="utf-8"))
        after = json.loads(args.after.read_text(encoding="utf-8"))
        failed, good = check_failure(before, after, args.failed_header, args.location)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"weather failure check: {exc}\n")
    print(f"weather failure check passed: lastPull={failed} lastGoodPull={good}")


if __name__ == "__main__":
    main()
