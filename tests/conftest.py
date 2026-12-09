"""Shared test setup. The app reads its database paths from environment variables at import time, so
they are set HERE, before any app module is imported."""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT))

_tmp = Path(tempfile.mkdtemp(prefix="osu-forecast-test-"))
FORECAST_FIXTURE = _tmp / "forecasts.sqlite"
os.environ["OSU_FORECAST_DB_PATH"] = str(FORECAST_FIXTURE)


# The page tests need three Ohio State games that are "still to be played". Real upcoming games run out when the
# season ends, so the tests use a TEMPORARY COPY of the history database in which the last three regular-season 2026
# Ohio State games are set back to "not played yet". The real database is never touched, and the result no longer
# depends on today's date (a bowl game or the off-season can't change it).
HISTORY_FIXTURE = _tmp / "osu_weather.db"
os.environ["OSU_DB_PATH"] = str(HISTORY_FIXTURE)


def _build_history_fixture():
    shutil.copy(ROOT / "data" / "osu_weather.db", HISTORY_FIXTURE)
    db = sqlite3.connect(HISTORY_FIXTURE)
    ids = [r[0] for r in db.execute("""SELECT game_id FROM games WHERE season=2026 AND season_type='regular'
                                       AND (home_team='Ohio State' OR away_team='Ohio State')
                                       ORDER BY kickoff_utc DESC LIMIT 3""")]
    db.executemany("UPDATE games SET completed=0 WHERE game_id=?", [(i,) for i in ids])
    db.commit()
    db.close()
    return sorted(ids)


def _build_forecast_fixture():
    from pipeline.common import connect_forecasts
    f = connect_forecasts(FORECAST_FIXTURE)
    db = sqlite3.connect(HISTORY_FIXTURE)
    games = db.execute("""SELECT game_id FROM games WHERE season=2026 AND completed=0 AND season_type='regular'
                          AND (home_team='Ohio State' OR away_team='Ohio State') ORDER BY kickoff_utc""").fetchall()
    cols = ("snapshot_utc,game_id,status,source,hours_ahead,wind_sust,wind_gust,precip_prob,precip_amt,temp_f,"
            "wind_bin,precip_bin,temp_bin,precip_uncertain,note")
    if games:
        # an earlier pull (so the page can show a trend), then the latest one with hour-by-hour values in `detail`
        f.execute(f"INSERT INTO forecast_snapshots({cols}) VALUES ('2026-10-27T18:00:00',?, 'ok','nws',84,12,21,40,0.03,54,'moderate','light','mild',0,NULL)", (games[0][0],))
        hours = [{"time": f"2026-10-31T{h}:00:00+00:00", "wind": w, "gust": g, "pop": p, "rain_in": r, "temp_f": t}
                 for h, w, g, p, r, t in ((23, 14, 24, 50, 0.02, 53), ("00", 17, 28, 60, 0.03, 51), ("01", 16, 27, 60, 0.02, 50),
                                          ("02", 13, 22, 40, 0.01, 49))]
        f.execute(f"INSERT INTO forecast_snapshots({cols},detail) VALUES ('2026-10-28T18:00:00',?, 'ok','nws',60,17,28,60,0.08,51,'windy','light','mild',0,NULL,?)",
                  (games[0][0], json.dumps({"hours": hours})))
    if len(games) > 1:
        f.execute(f"INSERT INTO forecast_snapshots({cols}) VALUES ('2026-10-28T18:00:00',?, 'beyond_horizon',NULL,210,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'kickoff is 8.8 days out')", (games[1][0],))
    if len(games) > 2:
        f.execute(f"INSERT INTO forecast_snapshots({cols}) VALUES ('2026-10-28T18:00:00',?, 'ok','nws',100,12,20,50,NULL,60,'moderate','uncertain','mild',1,NULL)", (games[2][0],))
    f.commit()


_build_history_fixture()
_build_forecast_fixture()


@pytest.fixture(autouse=True)
def _tests_never_write_the_real_run_summary(monkeypatch):
    """Inside GitHub Actions the variable GITHUB_STEP_SUMMARY points at the run's public Summary page.
    The refresh workflow runs these tests first, and the forecast tests exercise code that writes a summary --
    so without this, FAKE forecasts ("USC at Ohio State | windy") appeared on the real run page next to the real
    result. Every test now starts without it; a test that wants it sets it to its own temp file."""
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
