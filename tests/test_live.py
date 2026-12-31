from zoneinfo import ZoneInfo

from collect import live

TZ = ZoneInfo("America/Chicago")


def test_live_progress_of_a_collect():
    live.end()
    assert live.snapshot() is None                       # nothing running
    live.begin(TZ)
    live.step("lists")
    live.step("workday", total=3)
    live.working("wd1", "Micron")
    live.working("wd5", "Adobe")
    s = live.snapshot()
    assert s["step"] == "workday" and s["current"] == ["Adobe", "Micron"]
    steps = {x["key"]: x for x in s["steps"]}
    assert steps["lists"]["finished"] and "finished" not in steps["workday"] and "started" not in steps["enrich"]
    live.done(1, 3, slot="wd1", note={"name": "Micron", "rows": 4})
    for i in range(7):
        live.done(2, 3, note={"name": f"x{i}"})
    s = live.snapshot()
    assert s["current"] == ["Adobe"] and s["steps"][2]["done"] == 2 and s["steps"][2]["total"] == 3
    assert len(s["feed"]) == live.FEED and s["feed"][0]["name"] == "x6"          # newest first, last few only
    live.step("enrich")
    assert live.snapshot()["feed"] == [] and live.snapshot()["current"] == []    # a new step starts clean
    live.end()
    assert live.snapshot() is None
