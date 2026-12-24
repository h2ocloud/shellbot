#!/usr/bin/env python3
"""The office's skill machine (office_arcade.py): an upright arcade machine in the lobby, for now honest decoration.

Asked for: put the skill machine in the office now, as decoration, and give it its function once a team skill library is
connected. So: a built-in object (furniture arcade, a toolbar button, in the registry), one entry that says whether the team
skill library is switched on and where to connect it, no action, nothing read but that switch.
Run: .venv/bin/python tests_office_arcade.py
"""
import os
import sys
from pathlib import Path

os.environ["SHELLFRAME_TESTS"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import api_office_objects  # noqa: E402
import office_arcade  # noqa: E402
import office_objects as oo  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {str(detail)[:300]}")


print("the declaration")
d = office_arcade.DECLARATION
check("a built-in object in the registry, drawn as the arcade machine, with a toolbar button",
      any(isinstance(o, office_arcade.Arcade) for o in api_office_objects.builtin_objects()) and d["furniture"] == "arcade"
      and d["furniture"] in oo.FURNITURE and d["button"] is True and d["place"] in oo.PLACES, d)
check("it offers no action and no filter (decoration for now)", d["actions"] == [] and d["filters"] == [] and d["sorts"] == [])
check("its words in both languages, no internal names", all(d[k]["en"] and d[k]["zh"] for k in ("title", "short", "subtitle")))

print("not connected")
a = office_arcade.Arcade()
off = oo.Ctx("zh", team_skills=lambda: False)
lst = a.list(off)
check("one entry: not connected yet, and where to connect", lst["total"] == 1 and lst["items"][0]["title"] == "團隊 skill 庫：還沒接上"
      and "設定 → 連結" in lst["items"][0]["subtitle"], lst)
it = a.item(off, "status")
check("opened: says it is decoration until connected, and how (Settings → Connect → Team skill library)",
      "還沒接上" in it["markdown"] and "設定 → 連結 → 團隊 skill 庫" in it["markdown"] and "擺設" in it["markdown"] and it["actions"] == [], it)
check("a provider that fails, or none at all, is 'not connected'", a.list(oo.Ctx("zh", team_skills=lambda: 1 / 0))["items"][0]["title"] == "團隊 skill 庫：還沒接上"
      and a.list(oo.Ctx("zh"))["items"][0]["title"] == "團隊 skill 庫：還沒接上")
check("an unknown entry id is nothing", a.item(off, "../../etc") == {})

print("switched on")
on = oo.Ctx("en", team_skills=lambda: True)
lst = a.list(on)
check("English, switched on: says so, that it works once the address and key are filled in, and that a list here comes later",
      lst["items"][0]["title"] == "Team skill library: switched on" and "Once its address and your key are filled in" in lst["items"][0]["subtitle"]
      and "later" in lst["items"][0]["subtitle"], lst)
check("…opened: never claims tabs can already use it; says switched on alone is not enough", "Switched on alone, without them, it cannot." in a.item(on, "status")["markdown"]
      and "can already" not in a.item(on, "status")["markdown"])
zh_on = a.item(oo.Ctx("zh", team_skills=lambda: True), "status")["markdown"]
check("…in Chinese too", "填好網址和你的金鑰後" in zh_on and "只打開、還沒填，就還不能用" in zh_on and "已經能找" not in zh_on, zh_on)

print("what the host makes of it")
reg = oo.Registry([a], lambda: [])
desc = reg.describe(off, "zh")
mine = [x for x in desc if x["id"] == "arcade"]
check("the registry describes it (title, short, furniture)", mine and mine[0]["title"] == "技能機" and mine[0]["short"] == "技能" and mine[0]["furniture"] == "arcade", desc)

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
