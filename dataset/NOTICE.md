# humidity_LOC-WARE-001.csv

Weather data by [Open-Meteo.com](https://open-meteo.com/), licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Pulled from the [Open-Meteo historical weather API](https://open-meteo.com/en/docs/historical-weather-api) with [this request](https://archive-api.open-meteo.com/v1/archive?latitude=40.26407&longitude=-76.79541&start_date=2025-11-20&end_date=2026-02-01&hourly=relative_humidity_2m,dew_point_2m,temperature_2m&timezone=UTC) for 40.26407, -76.79541, hourly `relative_humidity_2m`, `dew_point_2m`, `temperature_2m`, 2025-11-20 to 2026-02-01 UTC. No `models` parameter, so the values come from Open-Meteo's default `best_match` selection; which reanalysis or model fed each hour is Open-Meteo's choice, not ours. That page lists the upstream datasets and how to cite them.

Changed: every timestamp moved forward 364 days (2025-11-20 becomes 2026-11-19, same weekday), hours with no humidity value dropped, and the columns `LocationId` and `Source` added. `Source` keeps the original date of each row. `build_humidity_replay.py` does all of this and rebuilds the file.

The MIT license in the repository root covers the code, not this data.
