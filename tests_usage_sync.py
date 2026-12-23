#!/usr/bin/env python3
"""用量不同步（v0.64）：沒綁帳號的分頁，頂列膠囊與帳號面板要看同一份讀數。

回報的現象：帳號面板「目前 SESSION：未登入」、下一個 SESSION 那個帳號列 4% / 92%，
同時膠囊卻是 ⚠ 0% / 85%（沿用舊資料）。分頁沒綁帳號 → 跑的是 ~/.claude 的全域登入。

驗：
  1. 對得到：全域登入與某個已登記帳號嚴格同一人（email＋組織＋方案）→ 膠囊與面板共用
     一份快取與冷卻；面板查新 → 膠囊拿到新值、不再 stale；之後輪詢零額外查詢
  2. 對不到／不同人：不共用（email 同但組織不同、方案不同、憑證與帳號資料對不上、有兩個
     候選），各用各的 token
  3. 「目前 SESSION」：沒綁帳號顯示實際在用的全域帳號（標「全域」）；真的沒登入才是 None
  4. 重新登入：auth 失敗的冷卻在憑證換掉後清除一次；429／網路失敗不清；沒換就不清
  6. 帳號紀錄是 None、行程卻跑在別的 CLAUDE_CONFIG_DIR：膠囊讀那個目錄的帳號，不讀全域登入；
     共用快取不會拿到別的目錄的讀數，一般分頁的查詢次數不變

全部離線：urlopen、鑰匙圈、設定檔都是假的，不打真 API、不讀真鑰匙圈。
跑法：.venv/bin/python tests_usage_sync.py
"""
import json
import os
import sys
import tempfile
import types
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).parent
sys.modules.setdefault("webview", MagicMock())
sys.modules.setdefault("bridge_telegram", MagicMock())
sys.path.insert(0, str(HERE))

import account_manager as AM  # noqa: E402
import api_host  # noqa: E402
import usage_probe as U  # noqa: E402
from api_accounts import AccountsApiMixin  # noqa: E402
from tests_usage_probe import (  # noqa: E402
    FakeClock, GOOD_API_PAYLOAD, TokenAwareUrlopen, http_error, probe_env)

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


NEW_PAYLOAD = {
    "five_hour": {"utilization": 4.0, "resets_at": "2026-07-03T18:00:00+08:00"},
    "seven_day": {"utilization": 92.0, "resets_at": "2026-07-07T09:00:00+08:00"},
}

DEMO = "demo@example.test"
FAR_FUTURE_MS = 4_000_000_000_000


class World:
    """一台假機器：~/.claude.json、全域鑰匙圈、profile 鑰匙圈、設定檔。"""

    def __init__(self, email=DEMO, org="Demo Org", plan="team", token="tok-global",
                 tier_ok=True, signed_in=True):
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get("SHELLFRAME_TEST_ROOT") or None)
        self.home = Path(self.tmp.name)
        self.email, self.org, self.plan = email, org, plan
        self.token, self.expires = token, 1
        self.tier_ok = tier_ok
        self.signed_in = signed_in
        self.profile_tokens = {}      # CLAUDE_CONFIG_DIR -> token
        self.cfg = {}
        self.write_claude_json()
        self.am = AM.AccountManager(
            root=self.home / "profiles", home=self.home,
            keychain_getter=self.keychain,
            profile_keychain_reader=lambda d: {"claudeAiOauth": {
                "accessToken": self.profile_tokens.get(str(d), ""), "expiresAt": FAR_FUTURE_MS}})

    def write_claude_json(self):
        data = {}
        if self.signed_in:
            data = {"oauthAccount": {
                "emailAddress": self.email, "organizationName": self.org,
                "organizationRateLimitTier": "tier-a", "userRateLimitTier": "tier-a"}}
        (self.home / ".claude.json").write_text(json.dumps(data))

    def keychain(self):
        if not self.signed_in:
            return {}
        return {"claudeAiOauth": {
            "accessToken": self.token, "refreshToken": "r-" + self.token,
            "expiresAt": self.expires, "subscriptionType": self.plan,
            "rateLimitTier": "tier-a" if self.tier_ok else "tier-other"}}

    def oauth(self, env=None):
        d = (env or {}).get("CLAUDE_CONFIG_DIR")
        if d:
            return {"accessToken": self.profile_tokens.get(d, ""), "expiresAt": FAR_FUTURE_MS}
        return self.keychain().get("claudeAiOauth") or {}

    def close(self):
        self.tmp.cleanup()


class Host(AccountsApiMixin):
    def __init__(self, world):
        self.sessions = {}
        self.world = world

    @staticmethod
    def _single_account_state(provider):
        return {"current": None, "global": None, "accounts": [], "logged_in": False,
                "single_account": True}

    def _install_info(self, provider):
        return {}

    @staticmethod
    def _live_config_dir(s, provider):
        """Stand-in for main.Api._live_config_dir: the folder the tab's CLI really runs in."""
        live = getattr(s, "live_dir", "") if provider == "claude" else ""
        if live == "boom":
            raise RuntimeError("tmux down")
        return live


saved_fakes = {}


def make(world, clock, net):
    """把 usage_probe 與 api_host 接到假世界。回傳 (host, ctx)。"""
    ctx = probe_env(clock, net)
    ctx.__enter__()
    U._claude_oauth = world.oauth
    # 不碰真的鑰匙圈與 ~/.claude.json：profile 鑰匙圈與全域帳號標籤都換成假的
    saved_fakes.update(kc=AM.read_claude_profile_keychain, acct=U._claude_account)
    AM.read_claude_profile_keychain = lambda d: {"claudeAiOauth": world.oauth({"CLAUDE_CONFIG_DIR": str(d)})}
    # 帶 config_dir 時交給真的函式（它只讀那個假目錄的 .claude.json 與假的 _claude_oauth）
    real_acct = saved_fakes["acct"]
    U._claude_account = lambda config_dir=None: (
        real_acct(config_dir) if config_dir else f"{world.email} · Team")
    U.PROVIDERS = ("claude",)
    ns = {
        "ACCOUNT_MANAGER": world.am, "account_manager": AM, "usage_probe": U,
        "load_config": lambda: world.cfg, "save_config": lambda c: None,
        "IS_WIN": False, "_swallow": lambda *a, **k: None,
    }
    api_host.bind(ns)
    host = Host(world)
    host.sessions["s1"] = types.SimpleNamespace(cmd="claude", account_refs={})
    return host, ctx


_ORIG_PROVIDERS = U.PROVIDERS


def done(ctx, world):
    AM.read_claude_profile_keychain = saved_fakes["kc"]
    U._claude_account = saved_fakes["acct"]
    U.PROVIDERS = _ORIG_PROVIDERS
    ctx.__exit__(None, None, None)
    world.close()


def brief(host, sid="s1"):
    return json.loads(host.tab_usage_brief(sid))


# ── 1. 對得到：共用 ───────────────────────────────────────────────────────
print("1. 沒綁帳號的分頁與面板對到同一個帳號 → 共用快取")
world = World()
clock = FakeClock()
net = TokenAwareUrlopen({"tok-global": http_error(429)})
host, ctx = make(world, clock, net)
try:
    b0 = brief(host)                      # 登入前／被擋：膠囊查不到
    check("起點：膠囊沒有數字（429、無舊資料）", not b0.get("five_hr") and not b0.get("week"), b0)
    ref = host.sessions["s1"] and host._global_login("claude", host._account_config())[0]
    check("全域登入對到已登記的 profile（email＋組織＋方案相同）", bool(ref), ref)
    # 之前有一次好讀數，後來被擋 → 膠囊沿用舊值 + stale
    net.outcomes["tok-global"] = GOOD_API_PAYLOAD
    clock.now += 100
    b1 = brief(host)
    check("好讀數進來：膠囊 18% / 20%", b1["five_hr"]["pct"] == 18 and not b1["stale"], b1)
    net.outcomes["tok-global"] = http_error(429)
    clock.now += 100
    b2 = brief(host)
    check("再被擋：膠囊沿用舊值並標 stale（⚠）", b2["stale"] and b2["five_hr"]["pct"] == 18, b2)
    check("膠囊結果帶 account_ref", b2.get("account_ref") == ref, b2.get("account_ref"))
    # 面板用同一個帳號再查，這次成功（冷卻期過後）
    net.outcomes["tok-global"] = NEW_PAYLOAD
    clock.now += 100
    panel = json.loads(host.account_usage_all(True))["providers"]["claude"]
    row = panel[ref]
    check("面板那一列拿到新值 4% / 92%", row["five_hr"]["pct"] == 4 and row["week"]["pct"] == 92, row)
    check("面板那一列標為目前登入", row["is_current_login"] is True)
    calls = len(net.calls)
    b3 = brief(host)
    check("面板查新之後，膠囊直接拿到新值、不再 stale", b3["five_hr"]["pct"] == 4
          and b3["week"]["pct"] == 92 and not b3["stale"], b3)
    check("…而且是同一份快取：膠囊沒有再打 API", len(net.calls) == calls, net.calls)
    # 輪詢次數：45s TTL 內連續輪詢與開關面板都不增加查詢
    for _ in range(5):
        brief(host)
        host.account_usage_all(False)
    check("正常輪詢（膠囊×5＋面板×5）零額外查詢", len(net.calls) == calls, net.calls)
finally:
    done(ctx, world)

print("1b. 反方向：膠囊查到新值 → 面板那一列直接用，不再查")
world = World()
clock = FakeClock()
net = TokenAwareUrlopen({"tok-global": NEW_PAYLOAD})
host, ctx = make(world, clock, net)
try:
    b = brief(host)
    ref = b["account_ref"]
    n = len(net.calls)
    row = json.loads(host.account_usage_all(False))["providers"]["claude"][ref]
    check("面板那一列 = 膠囊剛查到的值", row["five_hr"]["pct"] == 4 and row["week"]["pct"] == 92, row)
    check("面板沒有另外打 API", len(net.calls) == n, net.calls)
finally:
    done(ctx, world)

print("1c. 分頁綁的就是全域登入的那個帳號 → 同樣共用（不再各打一次 profile token）")
world = World()
clock = FakeClock()
net = TokenAwareUrlopen({"tok-global": NEW_PAYLOAD, "tok-profile": GOOD_API_PAYLOAD})
host, ctx = make(world, clock, net)
try:
    cfg = host._account_config()
    ref = host._global_login("claude", cfg)[0]
    world.profile_tokens[str(world.am._profile_dir("claude", ref))] = "tok-profile"
    host.sessions["s1"].account_refs = {"claude": ref}
    b = brief(host)
    check("綁定且是全域帳號：走共用快取（global token，4%）", b["five_hr"]["pct"] == 4, b)
    check("沒有用 profile token 另打", "tok-profile" not in net.calls, net.calls)
finally:
    done(ctx, world)

# ── 2. 不同人不共用 ───────────────────────────────────────────────────────
print("2. 不同帳號不共用快取")
world = World()
try:
    prof = {"id": "claude-x", "email": "Demo@Example.test ", "organization": "demo  org", "plan": "TEAM"}
    cfg = {"accounts": {"profiles": {"claude": [prof]}}}
    disc = {"email": DEMO, "organization": "Demo Org", "plan": "team"}
    check("大小寫／空白差異仍視為同一人", world.am.match_profile(cfg, "claude", disc) == "claude-x")
    check("email 相同、組織不同 → 不是同一人",
          world.am.match_profile(cfg, "claude", {**disc, "organization": "Other Org"}) is None)
    check("email 相同、方案不同（team vs pro）→ 不是同一人",
          world.am.match_profile(cfg, "claude", {**disc, "plan": "pro"}) is None)
    check("email 不同 → 不是同一人",
          world.am.match_profile(cfg, "claude", {**disc, "email": "other@example.test"}) is None)
    check("憑證與帳號資料對不上（mismatch）→ 不比對",
          world.am.match_profile(cfg, "claude", {**disc, "mismatch": {"x": 1}}) is None)
    check("沒有 email → 不比對", world.am.match_profile(cfg, "claude", {**disc, "email": ""}) is None)
    cfg2 = {"accounts": {"profiles": {"claude": [prof, {**prof, "id": "claude-y"}]}}}
    check("兩個候選（有歧義）→ 不比對", world.am.match_profile(cfg2, "claude", disc) is None)
finally:
    world.close()

print("2b. 全域登入對不到任何 profile：膠囊維持全域鍵，面板別的帳號用自己的 token")
world = World(tier_ok=False)          # 憑證與帳號資料對不上 → ensure() 不登記、不比對
clock = FakeClock()
net = TokenAwareUrlopen({"tok-global": NEW_PAYLOAD, "tok-b": GOOD_API_PAYLOAD})
host, ctx = make(world, clock, net)
try:
    cfg = host._account_config()
    other = {"id": "claude-b", "email": "b@example.test", "organization": "B Org", "plan": "pro", "label": "b@example.test"}
    cfg.setdefault("accounts", {}).setdefault("profiles", {}).setdefault("claude", []).append(other)
    world.am._profile_dir("claude", "claude-b").mkdir(parents=True, exist_ok=True)
    world.profile_tokens[str(world.am._profile_dir("claude", "claude-b"))] = "tok-b"
    b = brief(host)
    check("膠囊用全域 token（4%），沒有 account_ref", b["five_hr"]["pct"] == 4 and not b.get("account_ref"), b)
    panel = json.loads(host.account_usage_all(True))["providers"]["claude"]
    check("別的帳號列用自己的 token（18%），沒被膠囊的數字蓋掉",
          panel["claude-b"]["five_hr"]["pct"] == 18, panel.get("claude-b"))
    check("它不是目前登入", panel["claude-b"]["is_current_login"] is False)
    check("膠囊沒被別的帳號的數字污染", brief(host)["five_hr"]["pct"] == 4)
finally:
    done(ctx, world)

# ── 3. 目前 SESSION ───────────────────────────────────────────────────────
print("3. 「目前 SESSION」：沒綁帳號顯示實際在用的全域帳號")
world = World()
clock = FakeClock()
net = TokenAwareUrlopen({"tok-global": NEW_PAYLOAD})
host, ctx = make(world, clock, net)
try:
    st = json.loads(host.account_state("s1"))["providers"]["claude"]
    check("current 是全域登入的帳號", (st["current"] or {}).get("email") == DEMO, st["current"])
    check("標成全域登入", st.get("current_source") == "global_login", st.get("current_source"))
    check("current.id 與帳號列的 id 相同（那一列會標目前）", st["current"]["id"]
          in [a["id"] for a in st["accounts"]], st["current"])
    host.sessions["s1"].account_refs = {"claude": None}
    st = json.loads(host.account_state("s1"))["providers"]["claude"]
    check("account_refs 是 None 一樣顯示全域帳號", (st["current"] or {}).get("email") == DEMO)
    ref = st["current"]["id"]
    host.sessions["s1"].account_refs = {"claude": ref}
    st = json.loads(host.account_state("s1"))["providers"]["claude"]
    check("有綁帳號時維持原樣（不標全域）", st["current"]["id"] == ref and not st.get("current_source"), st)
    check("沒有分頁（sid 空）維持原樣", "current_source" not in
          json.loads(host.account_state(""))["providers"]["claude"])
finally:
    done(ctx, world)

world = World(signed_in=False)
clock = FakeClock()
net = TokenAwareUrlopen({})
host, ctx = make(world, clock, net)
try:
    st = json.loads(host.account_state("s1"))["providers"]["claude"]
    check("真的查不到登入 → current 為空（面板才顯示未登入）", st["current"] is None, st["current"])
finally:
    done(ctx, world)

# ── 4. 重新登入清掉失敗冷卻 ───────────────────────────────────────────────
print("4. 重新登入後，auth 失敗的冷卻被清掉")
world = World(token="tok-old")
clock = FakeClock()
net = TokenAwareUrlopen({"tok-old": http_error(401), "tok-new": NEW_PAYLOAD})
host, ctx = make(world, clock, net)
try:
    b = brief(host)
    check("登入過期：401，查不到", not b.get("five_hr"), b)
    n = len(net.calls)
    clock.now += 10
    brief(host)
    check("憑證沒變：冷卻期內不重查", len(net.calls) == n, net.calls)
    world.token, world.expires = "tok-new", 2          # 使用者重新 /login
    clock.now += 10                                     # 仍在 60 秒冷卻內
    b = brief(host)
    check("重新登入後：冷卻被清掉，馬上用新憑證重查（4% / 92%）",
          (b.get("five_hr") or {}).get("pct") == 4 and (b.get("week") or {}).get("pct") == 92
          and not b.get("stale"), b)
    check("只多一次查詢", len(net.calls) == n + 1, net.calls)
finally:
    done(ctx, world)

print("4b. 429 不清冷卻（429 很敏感）；憑證自己更新也不會讓 429 的帳號被連打")
world = World(token="tok-a")
clock = FakeClock()
net = TokenAwareUrlopen({"tok-a": http_error(429), "tok-b": NEW_PAYLOAD})
host, ctx = make(world, clock, net)
try:
    brief(host)
    n = len(net.calls)
    world.token, world.expires = "tok-b", 5
    clock.now += 10
    brief(host)
    check("429 之後憑證換了也照樣冷卻", len(net.calls) == n, net.calls)
    clock.now += 100
    b = brief(host)
    check("冷卻過了才重查", (b.get("five_hr") or {}).get("pct") == 4 and len(net.calls) == n + 1, (b, net.calls))
finally:
    done(ctx, world)

print("4c. 沒有憑證 → 之後登入也算重新登入")
world = World(signed_in=False)
clock = FakeClock()
net = TokenAwareUrlopen({"tok-global": NEW_PAYLOAD})
host, ctx = make(world, clock, net)
try:
    brief(host)
    check("沒登入：沒有打 API", net.calls == [], net.calls)
    world.signed_in = True
    world.write_claude_json()
    clock.now += 5
    b = brief(host)
    check("登入後 5 秒內就讀得到（沒有被 60 秒冷卻擋住）", b.get("five_hr", {}).get("pct") == 4, b)
finally:
    done(ctx, world)

print("4d. 面板（每帳號快取）同樣：auth 失敗後憑證換掉就清冷卻")
world = World(token="tok-global")
clock = FakeClock()
net = TokenAwareUrlopen({"tok-p": http_error(401), "tok-p2": NEW_PAYLOAD})
host, ctx = make(world, clock, net)
try:
    cfg = host._account_config()
    other = {"id": "claude-b", "email": "b@example.test", "organization": "B Org", "plan": "pro", "label": "b@example.test"}
    cfg["accounts"]["profiles"]["claude"].append(other)
    d = world.am._profile_dir("claude", "claude-b")
    d.mkdir(parents=True, exist_ok=True)
    world.profile_tokens[str(d)] = "tok-p"
    row = json.loads(host.account_usage_all(True))["providers"]["claude"]["claude-b"]
    check("帳號 B：401 → 查不到", not row["five_hr"], row)
    n = len(net.calls)
    clock.now += 5
    host.account_usage_all(True)
    check("憑證沒變：連按「重新查用量」也不重打", len(net.calls) == n, net.calls)
    world.profile_tokens[str(d)] = "tok-p2"
    clock.now += 5
    row = json.loads(host.account_usage_all(True))["providers"]["claude"]["claude-b"]
    check("帳號 B 重新登入後馬上重查成功", row["five_hr"]["pct"] == 4, row)
finally:
    done(ctx, world)

# ── 5. 這台電腦的全域登入登出了，但同一個帳號的 profile 還有效 ─────────────────
# 回報：膠囊「用量 查不到」，但那個帳號其實查得到。鑰匙圈只剩空殼（accessToken ""），
# ~/.claude.json 還留著帳號 → 仍對到已登記的 profile → 走共用路徑讀全域空 token。
def signed_out_world(outcomes, profile_token="tok-profile"):
    world = World()
    clock = FakeClock()
    net = TokenAwareUrlopen(outcomes)
    host, ctx = make(world, clock, net)
    ref = host._global_login("claude", host._account_config())[0]
    if profile_token:
        world.profile_tokens[str(world.am._profile_dir("claude", ref))] = profile_token
    return world, clock, net, host, ctx, ref


print("5. 全域登入只剩空殼：綁那個帳號的分頁用它自己的 profile 讀")
world, clock, net, host, ctx, ref = signed_out_world({"tok-profile": GOOD_API_PAYLOAD})
try:
    check("起點：全域登入對到已登記的 profile", bool(ref), ref)
    world.token, world.expires = "", 0                # 刷新失敗後的空殼
    check("空殼仍對到同一個 profile（重現條件）",
          host._global_login("claude", host._account_config())[0] == ref)
    host.sessions["s1"].account_refs = {"claude": ref}
    b = brief(host)
    check("膠囊有數字（18% / 20%），不是查不到",
          (b.get("five_hr") or {}).get("pct") == 18 and (b.get("week") or {}).get("pct") == 20
          and not b.get("error"), b)
    check("用的是 profile 的 token，沒拿空 token 去打", net.calls == ["tok-profile"], net.calls)
    n = len(net.calls)
    row = json.loads(host.account_usage_all(False))["providers"]["claude"][ref]
    check("面板那一列同一份讀數，沒再打 API",
          (row.get("five_hr") or {}).get("pct") == 18 and len(net.calls) == n, (row, net.calls))
    host.sessions["s1"].account_refs = {}
    b = brief(host)
    check("沒綁帳號的分頁也一樣（同一個帳號）", (b.get("five_hr") or {}).get("pct") == 18
          and len(net.calls) == n, (b, net.calls))
finally:
    done(ctx, world)

print("5b. 全域 token 還在但被拒（401）：改用 profile，冷卻期內不重打")
world, clock, net, host, ctx, ref = signed_out_world(
    {"tok-global": http_error(401), "tok-profile": GOOD_API_PAYLOAD, "tok-new": NEW_PAYLOAD})
try:
    host.sessions["s1"].account_refs = {"claude": ref}
    b = brief(host)
    check("第一次：全域 401 之後改讀 profile（18%）", (b.get("five_hr") or {}).get("pct") == 18, b)
    check("各打一次：全域、profile", net.calls == ["tok-global", "tok-profile"], net.calls)
    clock.now += 10
    brief(host)
    check("再查：被拒的全域 token 不再打，profile 用快取", len(net.calls) == 2, net.calls)
    world.token, world.expires = "tok-new", 9          # 全域重新登入
    clock.now += 10
    b = brief(host)
    check("全域重新登入：回到共用讀數（4% / 92%）", (b.get("five_hr") or {}).get("pct") == 4
          and (b.get("week") or {}).get("pct") == 92, b)
    check("只多查一次（新的全域 token）", net.calls[2:] == ["tok-new"], net.calls)
finally:
    done(ctx, world)

print("5c. 全域空殼、那個帳號的 profile 也沒有 token：說清楚是這台電腦的登入登出了")
world, clock, net, host, ctx, ref = signed_out_world({}, profile_token="")
try:
    world.token, world.expires = "", 0
    b = brief(host)
    check("沒有數字、沒有打 API", not b.get("five_hr") and net.calls == [], (b, net.calls))
    check("仍是「查不到」那一類（膠囊不顯示錯誤代碼）", b.get("error") == "no_data", b)
    msg = b.get("error_message") or ""
    check("原因指向這台電腦本身的 Claude 登入，並說怎麼重新登入", "claude" in msg and (
        "這台電腦" in msg or "This computer" in msg), msg)
    clock.now += 10
    msg2 = brief(host).get("error_message") or ""
    check("冷卻期內再查，原因照樣說", msg2 == msg, msg2)
finally:
    done(ctx, world)

# ── 6. 帳號紀錄是 None，行程卻跑在另一個 CLAUDE_CONFIG_DIR ────────────────────
# reattach 後 account_refs 由 tmux marker 還原，marker 不在就是 None；行程仍帶著
# CLAUDE_CONFIG_DIR=<帳號 B 的 profile>。膠囊不可以讀全域登入（另一個帳號）的用量，
# 共用快取也不可以拿到 B 的讀數。
B_PROFILE = {"id": "claude-b", "email": "b@example.test", "organization": "B Org",
             "plan": "pro", "label": "b@example.test"}


def pct(d):
    return (d.get("five_hr") or {}).get("pct"), (d.get("week") or {}).get("pct")


def add_profile_b(world, host, token="tok-b"):
    cfg = host._account_config()
    cfg.setdefault("accounts", {}).setdefault("profiles", {}).setdefault("claude", []).append(dict(B_PROFILE))
    d = world.am._profile_dir("claude", "claude-b")
    d.mkdir(parents=True, exist_ok=True)
    world.profile_tokens[str(d)] = token
    return str(d)


def live_tab(host, live_dir, sid="s2"):
    host.sessions[sid] = types.SimpleNamespace(cmd="claude", account_refs={"claude": None},
                                               live_dir=live_dir)
    return sid


print("6. 帳號紀錄 None、行程跑在帳號 B 的目錄 → 膠囊讀 B（全域登入對得到 profile，會走共用快取那條）")
world = World()
clock = FakeClock()
net = TokenAwareUrlopen({"tok-global": NEW_PAYLOAD, "tok-b": GOOD_API_PAYLOAD})
host, ctx = make(world, clock, net)
try:
    g_ref = host._global_login("claude", host._account_config())[0]
    check("起點：全域登入對到已登記的 profile", bool(g_ref), g_ref)
    live_tab(host, add_profile_b(world, host))
    g = brief(host, "s1")
    check("一般分頁：全域讀數 4% / 92%", pct(g) == (4, 92), g)
    b = brief(host, "s2")
    check("B 目錄的分頁：B 的讀數 18% / 20%，不是全域的 4% / 92%", pct(b) == (18, 20), b)
    check("帳號標成 B", "b@example.test" in (b.get("account") or "")
          and DEMO not in (b.get("account") or ""), b.get("account"))
    check("account_ref 是 B（面板只會更新 B 那一列）", b.get("account_ref") == "claude-b", b.get("account_ref"))
    check("用 B 的 token 查了一次", net.calls.count("tok-b") == 1, net.calls)
    g2 = brief(host, "s1")
    check("一般分頁沒被 B 的讀數蓋掉", pct(g2) == (4, 92) and g2.get("account_ref") == g_ref, g2)
    check("一般分頁的查詢次數不變（45 秒內只查過一次全域）", net.calls.count("tok-global") == 1, net.calls)
    check("共用快取仍是全域登入的讀數", (U._claude_cache or {}).get("data", {}).get("5hr", [None])[0] == 4,
          U._claude_cache)
    row = json.loads(host.account_usage_all(False))["providers"]["claude"][g_ref]
    check("面板：全域登入那一列仍是 4%（沒被 B 污染）", row["five_hr"]["pct"] == 4, row)
finally:
    done(ctx, world)

print("6b. 反過來：B 目錄的分頁先查 → 一般分頁照樣是全域讀數")
world = World()
clock = FakeClock()
net = TokenAwareUrlopen({"tok-global": NEW_PAYLOAD, "tok-b": GOOD_API_PAYLOAD})
host, ctx = make(world, clock, net)
try:
    g_ref = host._global_login("claude", host._account_config())[0]
    live_tab(host, add_profile_b(world, host))
    b = brief(host, "s2")
    check("B 目錄的分頁先查：18% / 20%", pct(b) == (18, 20), b)
    g = brief(host, "s1")
    check("一般分頁接著查：4% / 92%（沒拿到 B 的讀數）", pct(g) == (4, 92) and g.get("account_ref") == g_ref, g)
    check("各查一次：B、全域", sorted(net.calls) == ["tok-b", "tok-global"], net.calls)
finally:
    done(ctx, world)

print("6c. 全域登入對不到任何 profile（走 probe_data 那條）：B 目錄的分頁一樣讀 B")
world = World(tier_ok=False)
clock = FakeClock()
net = TokenAwareUrlopen({"tok-global": NEW_PAYLOAD, "tok-b": GOOD_API_PAYLOAD})
host, ctx = make(world, clock, net)
try:
    check("起點：全域登入對不到 profile", host._global_login("claude", host._account_config())[0] is None)
    live_tab(host, add_profile_b(world, host))
    b = brief(host, "s2")
    check("B 目錄的分頁：18% / 20%", pct(b) == (18, 20), b)
    check("帳號標成 B、account_ref 是 B", "b@example.test" in (b.get("account") or "")
          and b.get("account_ref") == "claude-b", b)
    g = brief(host, "s1")
    check("一般分頁：全域 4% / 92%，沒有 account_ref", pct(g) == (4, 92) and not g.get("account_ref"), g)
finally:
    done(ctx, world)

print("6d. 行程跑在全域登入自己那個帳號的 profile → 照樣共用全域讀數（同 1c，不另打 profile token）")
world = World()
clock = FakeClock()
net = TokenAwareUrlopen({"tok-global": NEW_PAYLOAD, "tok-profile": GOOD_API_PAYLOAD})
host, ctx = make(world, clock, net)
try:
    g_ref = host._global_login("claude", host._account_config())[0]
    g_dir = world.am._profile_dir("claude", g_ref)
    g_dir.mkdir(parents=True, exist_ok=True)
    world.profile_tokens[str(g_dir)] = "tok-profile"
    live_tab(host, str(g_dir))
    b = brief(host, "s2")
    check("共用讀數 4% / 92%，account_ref 是全域那個帳號", pct(b) == (4, 92) and b.get("account_ref") == g_ref, b)
    check("沒有用 profile token 另打", "tok-profile" not in net.calls, net.calls)
finally:
    done(ctx, world)

print("6e. 行程的 CLAUDE_CONFIG_DIR 就是預設的 ~/.claude → 當成全域登入（跟一般分頁一樣）")
world = World()
clock = FakeClock()
net = TokenAwareUrlopen({"tok-global": NEW_PAYLOAD})
host, ctx = make(world, clock, net)
try:
    g_ref = host._global_login("claude", host._account_config())[0]
    default_dir = world.home / ".claude"
    default_dir.mkdir(parents=True, exist_ok=True)
    live_tab(host, str(default_dir))
    b = brief(host, "s2")
    check("全域讀數 4% / 92%，account_ref 是全域那個帳號", pct(b) == (4, 92) and b.get("account_ref") == g_ref, b)
    check("只查了全域一次", net.calls == ["tok-global"], net.calls)
finally:
    done(ctx, world)

print("6f. 沒登記成 profile 的目錄：讀那個目錄自己的登入，帳號名也是它的；不碰共用快取")
world = World()
clock = FakeClock()
net = TokenAwareUrlopen({"tok-global": NEW_PAYLOAD, "tok-u": GOOD_API_PAYLOAD})
host, ctx = make(world, clock, net)
try:
    g_ref = host._global_login("claude", host._account_config())[0]
    u_dir = world.home / "elsewhere"
    u_dir.mkdir()
    (u_dir / ".claude.json").write_text(json.dumps({"oauthAccount": {"emailAddress": "u@example.test"}}))
    world.profile_tokens[str(u_dir)] = "tok-u"
    live_tab(host, str(u_dir))
    b = brief(host, "s2")
    check("那個目錄的讀數 18% / 20%", pct(b) == (18, 20), b)
    check("帳號名是那個目錄的（u@），不是全域登入的", "u@example.test" in (b.get("account") or "")
          and DEMO not in (b.get("account") or ""), b.get("account"))
    check("沒有 account_ref（不會更新面板任何一列）", not b.get("account_ref"), b.get("account_ref"))
    g = brief(host, "s1")
    check("一般分頁：全域 4% / 92%", pct(g) == (4, 92), g)
    row = json.loads(host.account_usage_all(False))["providers"]["claude"][g_ref]
    check("面板：全域登入那一列是 4%", row["five_hr"]["pct"] == 4, row)
finally:
    done(ctx, world)

print("6g. 全域登入只剩空殼（面板該帳號改讀自己的 profile）：B 目錄分頁的讀數不會落到那一列")
world, clock, net, host, ctx, g_ref = signed_out_world({"tok-profile": NEW_PAYLOAD, "tok-b": GOOD_API_PAYLOAD})
try:
    world.token, world.expires = "", 0
    live_tab(host, add_profile_b(world, host))
    b = brief(host, "s2")
    check("B 目錄的分頁：18% / 20%", pct(b) == (18, 20) and b.get("account_ref") == "claude-b", b)
    row = json.loads(host.account_usage_all(False))["providers"]["claude"][g_ref]
    check("全域登入那個帳號的列：它自己的 4%，不是 B 的 18%", (row.get("five_hr") or {}).get("pct") == 4, row)
finally:
    done(ctx, world)

print("6h. 問不到分頁實際的目錄（例外）→ 照舊讀全域，不出錯")
world = World()
clock = FakeClock()
net = TokenAwareUrlopen({"tok-global": NEW_PAYLOAD})
host, ctx = make(world, clock, net)
try:
    live_tab(host, "boom")
    b = brief(host, "s2")
    check("全域讀數 4% / 92%，沒有 error", pct(b) == (4, 92) and not b.get("error"), b)
finally:
    done(ctx, world)

print(f"\n{passed} passed, {failed} failed")
if failed:
    sys.exit(1)
print("ALL PASS")
