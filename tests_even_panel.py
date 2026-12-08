#!/usr/bin/env python3
"""The Even endpoint's settings panel, Python side (even_panel.py, api_even.py, even_agent.serve's LAN switch).

Everything is fake or local: a temp state folder and config folder, the file token backend, a fake clipboard, fake
`tailscale` / `ifconfig` / `scutil` output, a recording bind (no real bind on a LAN address), loopback agents. Tokens
are generated here; every test that returns something to the page asserts the token is not in it. Addresses are
built at run time (or are documentation ranges). Run: .venv/bin/python tests_even_panel.py
"""
import http.client
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
TMP = Path(tempfile.mkdtemp(prefix="even-panel-test-"))
os.environ["SHELLFRAME_EVEN_TOKEN_BACKEND"] = "file"            # never the Keychain from a test
os.environ[__import__("even_store").STATE_ENV] = str(TMP / "state")

import api_even  # noqa: E402
import api_host  # noqa: E402
import even_agent as EA  # noqa: E402
import even_panel as EP  # noqa: E402
import even_store as ES  # noqa: E402
import sf_config  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


def ip(*parts):
    return ".".join(str(x) for x in parts)


TS_IP, LAN1, LAN2, LAN3 = ip(100, 64, 1, 9), ip(192, 168, 7, 21), ip(10, 4, 0, 8), ip(172, 20, 3, 4)
LOOP, LINKLOCAL, PUBLIC, CGNAT_OTHER, ALL = ip(127, 0, 0, 1), ip(169, 254, 3, 3), ip(198, 51, 100, 7), ip(100, 100, 5, 5), ip(0, 0, 0, 0)

# the state and config folders must be temporary ones: a miss here would write the real app's files
cfg_dir, state_dir = str(sf_config.config_dir()), str(ES.state_dir())
check("the config and state folders of this test are temporary", "shellframe-test" in cfg_dir
      and str(TMP) in state_dir and ".config/shellframe" not in cfg_dir, (cfg_dir, state_dir))

CFG = {"settings": {"experimental_even_agent": True},
       "agent_roster": {
           "alpha": {"label": "Alpha Bot", "responsibility": "Demo helper", "bot": {"avatar": {}}},
           "beta": {"label": "Beta Bot", "bot": {"avatar": {}}},
           "far": {"label": "Far Bot", "bot": {"external": {"kind": "webhook"}}},       # not local: never offered
           "plain": {"label": "Plain Role"}}}
sf_config.config_file().parent.mkdir(parents=True, exist_ok=True)
sf_config.config_file().write_text(json.dumps(CFG), encoding="utf-8")

# a fake clipboard and a fake config writer
CLIP = {"text": None, "ok": True, "avail": True, "n": 0}


def fake_copy(text):
    CLIP["n"] += 1
    if CLIP["ok"]:
        CLIP["text"] = text
    return CLIP["ok"]


ES.copy_to_clipboard = fake_copy
ES.clipboard_available = lambda: CLIP["avail"]
cfg_now = json.loads(json.dumps(CFG))


def fake_update(mutator):
    mutator(cfg_now)
    sf_config.config_file().write_text(json.dumps(cfg_now), encoding="utf-8")
    return cfg_now


api_host.bind({"load_config": lambda: cfg_now, "update_config": fake_update})


# ── the addresses ──────────────────────────────────────────────────────────
IFCONFIG = f"""lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384
\tinet {LOOP} netmask 0xff000000
en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tinet {LAN1} netmask 0xffffff00 broadcast x
\tstatus: active
en1: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tinet {LAN2} netmask 0xffffff00 broadcast x
\tstatus: inactive
en2: flags=8822<BROADCAST,SMART,SIMPLEX,MULTICAST> mtu 1500
\tinet {ip(192, 168, 99, 5)} netmask 0xffffff00 broadcast x
bridge0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tinet {LAN3} netmask 0xffff0000 broadcast x
\tstatus: active
en3: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tinet {LINKLOCAL} netmask 0xffff0000 broadcast x
\tinet {PUBLIC} netmask 0xffffff00 broadcast x
utun4: flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST> mtu 1280
\tinet {TS_IP} --> {TS_IP} netmask 0xffffffff
\tinet {CGNAT_OTHER} netmask 0xffffffff
"""
IP_O = (f"1: lo    inet {LOOP}/8 scope host lo\n2: eth0    inet {LAN1}/24 brd x scope global eth0\n"
        f"3: tailscale0    inet {TS_IP}/32 scope global tailscale0\n4: eth1    inet {PUBLIC}/24 scope global eth1\n")
IPCONFIG = f"Ethernet adapter Ethernet:\n   IPv4 Address. . . . . . . . . . . : {LAN1}\n   IPv4 Address. . . . . . . . . . . : {LAN2}\n"
# what `ipconfig` says on Windows for the same up interfaces as IFCONFIG (it lists connected adapters only)
IPCONFIG_UP = (f"Ethernet adapter Ethernet:\n   IPv4 Address. . . . . . . . . . . : {LAN1}\n\n"
               f"Ethernet adapter Bridge:\n   IPv4 Address. . . . . . . . . . . : {LAN3}\n")


class Out:
    def __init__(self, text, code=0):
        self.stdout, self.returncode = text, code


TAILNET = "tailnet-demo.ts.net"
ACCOUNT = "someone@example.invalid"
PEER_NAME = "peer-box-demo"


def status_json(backend="Running", ts_ip=TS_IP, dns="Office-Mac.tailnet-demo.ts.net.", suffix=TAILNET):
    """A `tailscale status --json` shape with the things the panel must never keep (tailnet, account, peers) filled in."""
    data = {"BackendState": backend, "MagicDNSSuffix": suffix or "", "CurrentTailnet": {"Name": ACCOUNT, "MagicDNSSuffix": suffix or ""},
            "Self": {"DNSName": dns or "", "TailscaleIPs": [ts_ip] if ts_ip else [], "UserID": 7},
            "User": {"7": {"LoginName": ACCOUNT}}, "Peer": {"nodekey:abc": {"HostName": PEER_NAME, "TailscaleIPs": [ip(100, 64, 8, 8)]}}}
    return json.dumps(data)


def fake_run_factory(ts_ip=TS_IP, dns="Office-Mac.tailnet-demo.ts.net.", hostname="Office-Mac", ifconfig=IFCONFIG, log=None,
                     backend="Running", suffix=TAILNET):
    def run(argv, **kw):
        if log is not None:
            log.append(list(argv))
        if argv[0] == "ifconfig":
            return Out(ifconfig)
        if argv[0] == "ipconfig":                    # Windows takes this path in private_lan_ips
            return Out(IPCONFIG_UP if ifconfig == IFCONFIG else "")
        if argv[0] == "scutil":
            return Out(hostname + "\n") if hostname else Out("", 1)
        if argv[1:] == ["ip", "-4"]:
            return Out((ts_ip or "") + "\n")
        if argv[1:] == ["status", "--json"]:
            return Out(status_json(backend, ts_ip, dns, suffix))
        raise OSError("unexpected command")
    return run


which = lambda name: "/fake/bin/tailscale" if name == "tailscale" else None

print("the addresses: private LAN only, MagicDNS only when present")
check("is_private_lan_ip: only RFC 1918",
      all(EA.is_private_lan_ip(x) for x in (LAN1, LAN2, LAN3, ip(172, 31, 255, 254), ip(172, 16, 0, 1)))
      and not any(EA.is_private_lan_ip(x) for x in (LOOP, LINKLOCAL, PUBLIC, TS_IP, CGNAT_OTHER, ALL, ip(172, 32, 0, 1), ip(172, 15, 0, 1),
                                                    ip(192, 0, 2, 1), "not an address", "::1", "fd00::1")))
check("parse_up_ipv4 skips an interface that is not UP and one that is inactive",
      EA.parse_up_ipv4(IFCONFIG).count(ip(192, 168, 99, 5)) == 0 and LAN2 not in EA.parse_up_ipv4(IFCONFIG)
      and LAN1 in EA.parse_up_ipv4(IFCONFIG))
lan_ips = EA.private_lan_ips(fake_run_factory())
check("ifconfig: the up private addresses, in order, nothing else", lan_ips == [LAN1, LAN3], lan_ips)


def run_ip_only(argv, **kw):
    if argv[0] == "ifconfig":
        raise OSError("no ifconfig")
    return Out(IP_O)


check("`ip -o addr` shape too", EA.private_lan_ips(run_ip_only) == [LAN1] if os.name != "nt" else True, EA.private_lan_ips(run_ip_only))
check("ipconfig shape parses (Windows output; not run on Windows here)", EA.parse_up_ipv4(IPCONFIG) == [LAN1, LAN2])
check("MagicDNS: Self.DNSName without its trailing dot", EA.tailscale_dns_name(fake_run_factory(), which) == "Office-Mac.tailnet-demo.ts.net")
check("MagicDNS absent: None", EA.tailscale_dns_name(fake_run_factory(dns=None), which) is None
      and EA.tailscale_dns_name(fake_run_factory(dns=""), which) is None)
check("MagicDNS that is not a host name is refused", EA.tailscale_dns_name(fake_run_factory(dns="bad name;rm -rf.ts.net."), which) is None)
check("LocalHostName + .local on macOS, nothing elsewhere",
      EA.local_host_name(fake_run_factory(), "darwin") == "Office-Mac.local" and EA.local_host_name(fake_run_factory(), "linux") is None
      and EA.local_host_name(fake_run_factory(hostname=None), "darwin") is None)
facts = EP.gather(fake_run_factory(), which, "darwin")
check("gather puts them together, with the Tailscale state", facts == {"ts_ip": TS_IP, "ts_name": "Office-Mac.tailnet-demo.ts.net", "lan_ips": [LAN1, LAN3],
                                                  "lan_name": "Office-Mac.local", "tailscale": {"state": "running", "magicdns": True}}, facts)

print("the Tailscale guide's detection")
NO_APP = lambda p: False
APP = lambda p: p == "/Applications/Tailscale.app"
which_none = lambda name: None
TSS = lambda **kw: EP.tailscale_state(fake_run_factory(**kw), which, NO_APP)
check("missing: no CLI on PATH, none at the known places, no app", EP.tailscale_state(fake_run_factory(), which_none, NO_APP) == {"state": "missing", "magicdns": False})
check("the app alone (no CLI) is not missing: stopped, the CLI cannot be asked",
      EP.tailscale_state(fake_run_factory(), which_none, APP) == {"state": "stopped", "magicdns": False})
check("a Windows install folder counts as installed", EP.tailscale_state(fake_run_factory(), which_none, lambda p: p.endswith("Tailscale") and "Program Files" in p)["state"] == "stopped")
check("running: Running with a 100.64/10 address, MagicDNS on", TSS() == {"state": "running", "magicdns": True})
check("running without MagicDNS: the flag is false (no suffix, or no DNSName)",
      TSS(suffix="") == {"state": "running", "magicdns": False} and TSS(dns="") == {"state": "running", "magicdns": False})
check("stopped: Stopped / NoState / Starting / an unknown backend state, and Running without a Tailscale address",
      all(TSS(backend=b)["state"] == "stopped" for b in ("Stopped", "NoState", "Starting", "Weird", "")) and TSS(ts_ip=None)["state"] == "stopped"
      and TSS(ts_ip=LAN1)["state"] == "stopped")
check("needs_login: NeedsLogin and NeedsMachineAuth", TSS(backend="NeedsLogin") == {"state": "needs_login", "magicdns": False}
      and TSS(backend="NeedsMachineAuth")["state"] == "needs_login")


def run_fails(argv, **kw):
    raise OSError("daemon not running")


def run_times_out(argv, **kw):
    raise subprocess.TimeoutExpired(argv, kw.get("timeout"))


def run_garbage(argv, **kw):
    return Out("The Tailscale daemon is not running\n", 1)


check("a CLI that fails, times out or prints no JSON: stopped (the app is installed)",
      all(EP.tailscale_state(r, which, NO_APP) == {"state": "stopped", "magicdns": False} for r in (run_fails, run_times_out, run_garbage)))
timeouts = []
EP.tailscale_state(lambda argv, **kw: (timeouts.append(kw.get("timeout")), Out(status_json()))[1], which, NO_APP)
check("the status command is asked with a 3 s timeout", timeouts == [3], timeouts)
ans = TSS()
check("only the state and the flag come back: no tailnet, account, address or peer in the answer",
      set(ans) == {"state", "magicdns"} and all(x not in json.dumps(ans) for x in (TAILNET, ACCOUNT, PEER_NAME, TS_IP, "Office")), ans)
check("gather: a CLI that will not answer but an up Tailscale address is running (App Store build)",
      EP.gather(fake_run_factory(ts_ip=TS_IP, backend="Weird"), which, "darwin")["tailscale"]["state"] == "running")
check("gather: NeedsLogin stays needs_login; nothing up and a failing CLI is stopped",
      EP.gather(fake_run_factory(backend="NeedsLogin", ts_ip=None), which, "darwin")["tailscale"]["state"] == "needs_login"
      and EP.gather(run_fails, which, "darwin")["tailscale"]["state"] == "stopped")
EP._FACTS.update(at=None, data=None)
calls = []
fr = fake_run_factory(log=calls)
orig_gather = EP.gather
EP.gather = lambda: orig_gather(fr, which, "darwin")
EP.net_facts(now=lambda: 100.0)
n_first = len([c for c in calls if c[1:] == ["status", "--json"]])
EP.net_facts(now=lambda: 101.0)
check("net_facts caches the Tailscale state with the other facts; force=True asks again",
      len([c for c in calls if c[1:] == ["status", "--json"]]) == n_first and (EP.net_facts(force=True, now=lambda: 101.0) is not None)
      and len([c for c in calls if c[1:] == ["status", "--json"]]) > n_first)
EP.gather = orig_gather
EP._FACTS.update(at=None, data=None)

print("the URL rows and their chips")
PORT = 18790
rows = EP.candidates(facts, PORT, [TS_IP], True, False)
by = {r["id"]: r for r in rows}
check("rows: Tailscale IP and name, each LAN IP, the LAN name, with the full URL",
      [r["id"] for r in rows] == ["ts_ip", "ts_name", "lan_ip:" + LAN1, "lan_ip:" + LAN3, "lan_name"]
      and by["ts_ip"]["url"] == f"http://{TS_IP}:{PORT}/v1/chat/completions"
      and by["ts_name"]["url"] == f"http://Office-Mac.tailnet-demo.ts.net:{PORT}/v1/chat/completions", rows)
check("running on Tailscale, LAN switch off: Tailscale rows usable, every LAN row 區網接收未開 (still listed)",
      by["ts_ip"]["state"] == by["ts_name"]["state"] == "usable"
      and {by[k]["state"] for k in ("lan_ip:" + LAN1, "lan_ip:" + LAN3, "lan_name")} == {"lan_off"})
rows = EP.candidates(facts, PORT, [TS_IP, LAN1], True, True)
by = {r["id"]: r for r in rows}
check("LAN switch on and bound to one LAN address: that row and the .local name are usable, the other LAN row is not",
      by["lan_ip:" + LAN1]["state"] == "usable" and by["lan_ip:" + LAN3]["state"] == "down" and by["lan_name"]["state"] == "usable")
rows = EP.candidates(facts, PORT, [], False, True)
check("the endpoint is not running: every row says 端點沒在跑 (LAN switch on) or 區網接收未開 only for LAN rows when it is off",
      {r["state"] for r in rows} == {"down"})
check("no MagicDNS, no LocalHostName: those two rows are not there",
      [r["id"] for r in EP.candidates(dict(facts, ts_name=None, lan_name=None), PORT, [TS_IP], True, False)]
      == ["ts_ip", "lan_ip:" + LAN1, "lan_ip:" + LAN3])
check("no Tailscale address: no Tailscale IP row",
      "ts_ip" not in [r["id"] for r in EP.candidates(dict(facts, ts_ip=None), PORT, [], False, False)])
check("no CGNAT, loopback, link-local or public address is ever a row",
      all(r["host"] not in (LOOP, LINKLOCAL, PUBLIC, CGNAT_OTHER) for r in EP.candidates(facts, PORT, [], False, True)))
check("status: running with Tailscale and the LAN",
      EP.status(True, True, facts, PORT, [TS_IP, LAN1]) == {"state": "running", "reason": "", "port": PORT, "tailscale": True, "lan": True})
check("status reasons: switch off / no Tailscale address / cannot bind",
      EP.status(False, False, facts, PORT, [])["reason"] == "off"
      and EP.status(True, False, dict(facts, ts_ip=None), PORT, [])["reason"] == "no_tailscale"
      and EP.status(True, False, facts, PORT, [])["reason"] == "cannot_bind")
calls = []
runner = fake_run_factory(log=calls)
now = [0.0]
EP._FACTS.update(at=None, data=None)
real_gather = EP.gather
EP.gather = lambda: real_gather(runner, which, "darwin")
EP.net_facts(now=lambda: now[0])
n1 = len(calls)
EP.net_facts(now=lambda: now[0] + 3)
check("the address commands are not run again within a few seconds", len(calls) == n1 and n1 > 0)
EP.net_facts(now=lambda: now[0] + 60)
check("…and are run again later (or when forced)", len(calls) > n1)
EP.gather = real_gather

print("serve: the LAN switch changes what is bound, never the all-interfaces address")
check("load_settings: lan is False by default and only a real true turns it on",
      EA.load_settings({})["lan"] is False and EA.load_settings({"even_agent": {"lan": "yes"}})["lan"] is False
      and EA.load_settings({"even_agent": {"lan": 1}})["lan"] is False and EA.load_settings({"even_agent": {"lan": True}})["lan"] is True)
check("listen_set: Tailscale only with the switch off; LAN addresses added, filtered, with it on; none without Tailscale",
      EA.listen_set(TS_IP, [LAN1, LAN3], False) == [TS_IP]
      and EA.listen_set(TS_IP, [LAN1, LOOP, ALL, LINKLOCAL, PUBLIC, CGNAT_OTHER, LAN1, LAN3, TS_IP], True) == [TS_IP, LAN1, LAN3]
      and EA.listen_set(None, [LAN1], True) == [] and EA.listen_set(ALL, [LAN1], True) == [])


class FakeServer:
    def __init__(self, host, port, binds, fail):
        if host in fail:
            raise OSError("in use")
        self.host, self.port, self.binds, self.up = host, port, binds, True
        binds.append((host, port))

    def serve_forever(self):
        while self.up:
            time.sleep(0.02)

    def shutdown(self):
        self.up = False

    def server_close(self):
        pass


def run_serve(name, lan_list, ts=TS_IP, fail=()):
    sd = TMP / name
    binds, state = [], {"lan": False, "port": 18999}
    live = {}
    stop = threading.Event()

    def bind(host, port):
        srv = FakeServer(host, port, binds, fail)
        live[host] = srv
        return srv

    th = threading.Thread(target=lambda: EA.serve(sd, stop=stop, resolve=lambda: state.get("ts", ts), lan_resolve=lambda: list(lan_list),
                                                  settings=lambda: dict(EA.DEFAULT_SETTINGS, **state), bind=bind, say=lambda m: None))
    th.start()
    return sd, binds, state, live, stop, th


def read_addr(sd, secs=5.0):
    """The address file's lines, waiting for the file: under load the endpoint may not have written it yet.
    Polls every 50 ms for up to `secs` until it exists and is non-empty, then reads it. [] on timeout."""
    path = sd / "even_agent.addr"
    end = time.time() + secs
    while True:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            text = ""
        if text.strip():
            return text.split()
        if time.time() >= end:
            return []
        time.sleep(0.05)


def until(cond, secs=6.0):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return cond()


old_t = (EA.RETRY_S, EA.RECHECK_S, EA.TICK_S)
EA.RETRY_S, EA.RECHECK_S, EA.TICK_S = 0.1, 5.0, 0.1                  # a long address re-check: the switch must not wait for it
sd, binds, state, live, stop, th = run_serve("lan1", [LAN1, LOOP, LAN3, LINKLOCAL, PUBLIC, CGNAT_OTHER, ALL])
up = lambda: [h for h, s in live.items() if s.up]
check("switch off: only the Tailscale address is bound", until(lambda: up() == [TS_IP]) and binds == [(TS_IP, 18999)], binds)
addr = read_addr(sd)
check("…and the address file's first line is that address (the rest are extra)", addr == [f"{TS_IP}:18999"], addr)
t0 = time.time()
state["lan"] = True
check("switch on: the private LAN addresses are bound too, each on its own address, within seconds (not after the long re-check)",
      until(lambda: sorted(up()) == sorted([TS_IP, LAN1, LAN3])) and time.time() - t0 < 3, (up(), binds))
check("…and nothing else: no loopback, link-local, public, other CGNAT, or the all-interfaces address",
      all(h in (TS_IP, LAN1, LAN3) for h, _ in binds) and all(h not in (ALL, "::", "") for h, _ in binds), binds)
addr = (sd / "even_agent.addr").read_text().split()
check("the address file lists the Tailscale address first, then the LAN ones", addr[0] == f"{TS_IP}:18999" and len(addr) == 3, addr)
state["lan"] = False
check("switch off again: the LAN listeners are closed, Tailscale stays", until(lambda: up() == [TS_IP]), up())
check("…and the address file is back to one line", until(lambda: (sd / "even_agent.addr").read_text().split() == [f"{TS_IP}:18999"]))
state["port"] = 18998
check("a port change rebinds on the new port", until(lambda: any(p == 18998 for _, p in binds)) and up() == [TS_IP])
stop.set()
th.join(10)
check("stopping closes every listener and removes the files", not up() and not (sd / "even_agent.addr").exists()
      and not (sd / "even_agent.pid").exists())
log_text = (sd / "even_agent.log").read_text()
check("the log names no LAN address", LAN1 not in log_text and LAN3 not in log_text)

sd, binds, state, live, stop, th = run_serve("lan2", [LAN1, LAN3], fail=(LAN1,))
state["lan"] = True
check("a LAN address that cannot be bound does not take the Tailscale listener or the other address down",
      until(lambda: sorted(up()) == sorted([TS_IP, LAN3])), up())
stop.set()
th.join(10)

sd, binds, state, live, stop, th = run_serve("lan3", [LAN1], ts=None)
state["lan"] = True
time.sleep(0.6)
check("no Tailscale address: nothing is bound, even with the LAN switch on", binds == [], binds)
state["ts"] = TS_IP
check("…and it binds (Tailscale and LAN) when the address appears", until(lambda: sorted(up()) == sorted([TS_IP, LAN1])), up())
state["ts"] = ip(100, 64, 1, 77)
check("an address change (a new network) is picked up by the re-check: the old one is dropped, the new one bound",
      until(lambda: ip(100, 64, 1, 77) in up() and TS_IP not in up(), 12), up())
stop.set()
th.join(10)
# the address file's order, and a LAN listener only while the Tailscale one is listening (recording binds; no real LAN bind)
EA.RECHECK_S = 0.3
NEW_TS = ip(100, 64, 1, 77)
fails = []
sd, binds, state, live, stop, th = run_serve("lan4", [LAN1, LAN3], fail=fails)
state["lan"] = True
check("lan4: Tailscale and both LAN addresses bound", until(lambda: sorted(up()) == sorted([TS_IP, LAN1, LAN3])), up())
state["ts"] = NEW_TS
check("the Tailscale address changes while the LAN switch is on: the new one is bound, the old one dropped",
      until(lambda: NEW_TS in up() and TS_IP not in up()), up())
check("…and the address file still has the Tailscale address first, then the LAN ones",
      until(lambda: (sd / "even_agent.addr").read_text().split()[:1] == [f"{NEW_TS}:18999"]
            and len((sd / "even_agent.addr").read_text().split()) == 3), (sd / "even_agent.addr").read_text())
check("…and the file's first line is what even_panel reads as the Tailscale address", EP._read_addrs(sd)[0] == (NEW_TS, 18999), EP._read_addrs(sd))
fails.append(ip(100, 64, 1, 78))
state["ts"] = ip(100, 64, 1, 78)
check("the Tailscale address changes to one that cannot be bound: the LAN listeners close too (nothing is served on the LAN alone)",
      until(lambda: up() == [] and not (sd / "even_agent.addr").exists()), (up(), binds[-3:]))
n_binds = len(binds)
time.sleep(1.0)
check("…and while that bind keeps failing no LAN address is bound (it retries the Tailscale one only)",
      len(binds) == n_binds and all(h not in (LAN1, LAN3) for h, _ in binds[n_binds:]), binds[n_binds:])
fails.clear()
check("…the retry binds the Tailscale address, then the LAN ones, the file Tailscale first",
      until(lambda: sorted(up()) == sorted([ip(100, 64, 1, 78), LAN1, LAN3]))
      and (sd / "even_agent.addr").read_text().split()[0] == f"{ip(100, 64, 1, 78)}:18999")
state["ts"] = None
check("Tailscale goes away: every listener closes, LAN included, and the file goes", until(lambda: up() == [] and not (sd / "even_agent.addr").exists()), up())
stop.set()
th.join(10)

sd, binds, state, live, stop, th = run_serve("lan5", [LAN1, LAN3], fail=[TS_IP])
state["lan"] = True
time.sleep(1.0)
check("the Tailscale bind fails from the start with the LAN switch on: no LAN address is bound, none served",
      binds == [] and up() == [] and not (sd / "even_agent.addr").exists(), binds)
check("…and the log says the Tailscale address could not be bound, without naming it",
      "cannot bind the Tailscale address" in (sd / "even_agent.log").read_text() and TS_IP not in (sd / "even_agent.log").read_text())
stop.set()
th.join(10)
EA.RETRY_S, EA.RECHECK_S, EA.TICK_S = old_t
src_agent = (HERE / "even_agent.py").read_text()
check("the endpoint source never names the all-interfaces address",
      not re.search(r"[\"']0\.0\.0\.0[\"']", src_agent) and '"::"' not in src_agent)

print("the panel's actions through the api methods, and a running endpoint")
api = api_even.EvenApiMixin()
outputs, tokens = [], []                              # every string given back to the page; every token that existed


def call(name, *args):
    out = getattr(api, name)(*args)
    outputs.append(out)
    return json.loads(out)


sd = ES.state_dir()
store = ES.Store(sd)


class Backend(EA.Backend):
    def handle(self, conn, text):
        return "ok"


srv = EA.make_server("127.0.0.1", 0, store, backend=Backend(), log=EA.Log(sd / "even_agent.log"))
threading.Thread(target=srv.serve_forever, daemon=True).start()
port = srv.server_address[1]


def models(token):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    c.request("GET", "/v1/models", headers={"Authorization": f"Bearer {token}"})
    r = c.getresponse()
    r.read()
    c.close()
    return r.status


r = call("even_panel_create", "Office Mac", "live", ["alpha", "beta"])
tok1 = CLIP["text"]
tokens.append(tok1)
check("create: ok, the new token is on the clipboard, the answer has an id and no token",
      r["ok"] is True and re.fullmatch(r"[0-9a-f]{8}", r["id"]) and tok1 and len(tok1) >= 40 and tok1 not in outputs[-1], r)
conn_id = r["id"]
check("…and a running endpoint accepts it at once (no restart)", models(tok1) == 200)
row = store.find(conn_id)
check("…the row is live with those bots, and the hash is the token's", row["mode"] == "live" and row["allow"] == ["alpha", "beta"]
      and row["token_sha256"] == ES.hash_token(tok1) and tok1 not in json.dumps(row))
st = json.loads(json.dumps(EP.snapshot(sd, cfg=cfg_now, facts=facts, running=True)))
check("the state lists the connection (name, mode, bot labels, last used) and the local bots only",
      st["connections"] == [{"id": conn_id, "name": "Office Mac", "mode": "live", "allow": [{"role": "alpha", "label": "Alpha Bot"},
                                                                                            {"role": "beta", "label": "Beta Bot"}], "last_used": 0}]
      and [b["role"] for b in st["bots"]] == ["alpha", "beta"] and st["clipboard"] is True, st["connections"])
check("the state has no token (not even a masked one) and no token field", tok1 not in json.dumps(st) and "token" not in json.dumps(list(st["connections"][0].keys())))
check("create: a taken name, a reserved name, an empty name and one too long are refused with a code, nothing created",
      [call("even_panel_create", n, "live", ["alpha"])["code"] for n in ("office mac", "Muse", "  ", "x" * 41)]
      == ["name_taken", "name_reserved", "name_empty", "name_long"] and len(store.load()) == 1)
check("create: no bot / an unknown bot / a Frame Link or external bot is refused",
      call("even_panel_create", "N1", "live", [])["code"] == "no_bots"
      and call("even_panel_create", "N2", "live", ["nobody"])["ok"] is False
      and call("even_panel_create", "N3", "live", ["far"])["ok"] is False and len(store.load()) == 1)
r = call("even_panel_create", "Read Only", "readonly", ["alpha", "beta"])
check("a read-only connection takes exactly one bot", r["ok"] is False and r["code"] == "one_bot")
r = call("even_panel_create", "Read Only", "readonly", ["beta"])
check("…and is made with that one", r["ok"] and store.find(r["id"])["mode"] == "readonly" and store.find(r["id"])["target"] == "beta")
tokens.append(CLIP["text"])
ro_id = r["id"]

CLIP["text"] = None
r = call("even_panel_copy_token", conn_id)
check("copy token: straight to the clipboard, nothing in the answer", r == {"ok": True} and CLIP["text"] == tok1 and tok1 not in outputs[-1])

r = call("even_panel_regenerate", conn_id)
tok2 = CLIP["text"]
tokens.append(tok2)
check("regenerate: a new token is on the clipboard, the answer has none", r == {"ok": True} and tok2 != tok1 and tok2 not in outputs[-1])
check("…a running endpoint rejects the old token and accepts the new one, with no restart", models(tok1) == 401 and models(tok2) == 200)
check("…the hash was swapped and the stored token is the new one",
      store.find(conn_id)["token_sha256"] == ES.hash_token(tok2) and ES.read_token(sd, conn_id) == tok2)
check("regenerate keeps the connection's name, mode and bots",
      store.find(conn_id)["name"] == "Office Mac" and store.find(conn_id)["allow"] == ["alpha", "beta"])

r = call("even_panel_set_bots", conn_id, ["beta"])
check("the allowed bots change; at least one is required", r == {"ok": True} and store.find(conn_id)["allow"] == ["beta"]
      and store.find(conn_id)["current"]["target"] == "beta" and call("even_panel_set_bots", conn_id, [])["code"] == "no_bots"
      and call("even_panel_set_bots", conn_id, ["far"])["ok"] is False and store.find(conn_id)["allow"] == ["beta"])
ES.Store(sd).update(conn_id, allow=["beta", "tab:s7"])
call("even_panel_set_bots", conn_id, ["alpha"])
check("a tab entry made in a terminal is kept when the bots are edited", store.find(conn_id)["allow"] == ["alpha", "tab:s7"], store.find(conn_id)["allow"])
r = call("even_panel_set_bots", ro_id, ["alpha"])
check("a read-only connection's single bot can be changed too", r["ok"] and store.find(ro_id)["target"] == "alpha")

check("a connection that is gone: copy, regenerate, bots and remove all say so",
      all(call(n, "deadbeef", *a)["code"] == "gone" for n, a in (("even_panel_copy_token", ()), ("even_panel_regenerate", ()),
                                                                 ("even_panel_set_bots", (["alpha"],)), ("even_panel_remove", ()))))
r = call("even_panel_remove", conn_id)
check("remove: ok", r == {"ok": True} and store.find(conn_id) is None)
check("…a running endpoint rejects the deleted token at once", models(tok2) == 401)
check("…the token and the working folder are gone", ES.read_token(sd, conn_id) is None and not (ES.conns_dir(sd) / conn_id).exists())

CLIP["avail"] = False
n_before = len(store.load())
before = CLIP["text"]
res = [call("even_panel_create", "NoClip", "live", ["alpha"]), call("even_panel_regenerate", ro_id), call("even_panel_copy_token", ro_id)]
check("no clipboard tool: create, regenerate and copy answer an error that says so; nothing is created or changed, no token is shown",
      all(x["ok"] is False and x["code"] == "no_clipboard" and "clipboard" in x["error"] for x in res) and len(store.load()) == n_before
      and store.find(ro_id)["token_sha256"] == ES.hash_token(tokens[1]) and CLIP["text"] == before
      and all(t not in outputs[-1] + outputs[-2] + outputs[-3] for t in tokens))
CLIP["avail"] = True
CLIP["ok"] = False
r = call("even_panel_create", "CopyFails", "live", ["alpha"])
check("the copy itself fails after a create: an error with the connection kept (copy it again from its row), still no token in the answer",
      r["ok"] is False and r["code"] == "copy_failed" and r.get("saved") is True and store.find(r["id"]) is not None)
CLIP["ok"] = True
call("even_panel_remove", r["id"])

print("the LAN switch and the URL copy")
r = call("even_panel_set_lan", True)
check("set_lan writes even_agent.lan = true to config.json (the endpoint reads it again within seconds)",
      r == {"ok": True, "lan": True} and json.loads(sf_config.config_file().read_text())["even_agent"]["lan"] is True
      and EA.load_settings()["lan"] is True)
call("even_panel_set_lan", False)
check("…and false turns it off; the rest of the block and the other settings stay",
      EA.load_settings()["lan"] is False and json.loads(sf_config.config_file().read_text())["settings"]["experimental_even_agent"] is True)
check("a value that is not exactly true is off", call("even_panel_set_lan", "true")["lan"] is False)
EP._FACTS.update(at=time.monotonic(), data=facts)
CLIP["text"] = None
r = call("even_panel_copy_url", "ts_name")
check("copy URL: only a listed row, the full URL goes to the clipboard",
      r == {"ok": True} and CLIP["text"] == f"http://Office-Mac.tailnet-demo.ts.net:{PORT}/v1/chat/completions", CLIP["text"])
CLIP["text"] = None
check("…an id that is not listed copies nothing", call("even_panel_copy_url", "lan_ip:" + PUBLIC)["code"] == "gone" and CLIP["text"] is None
      and call("even_panel_copy_url", "text to copy")["code"] == "gone")
r = json.loads(api.even_panel_state(False))
check("the api state: the panel's whole answer as JSON with a status, URL rows and connections",
      r["on"] is True and r["status"]["state"] == "stopped" and {u["id"] for u in r["urls"]} >= {"ts_ip", "ts_name"}
      and isinstance(r["connections"], list) and r["lan"] is False)

print("no token, URL or address in a log line; no token in anything the page got")
log_text = "\n".join(p.read_text() for p in sd.glob("even_agent.log*"))
check("the panel wrote log lines (ids and outcomes)", "panel create conn=" in log_text and "panel regenerate conn=" in log_text
      and "panel remove conn=" in log_text)
check("no token is in the log", all(t not in log_text for t in tokens))
check("no URL, host or address is in the log", "http://" not in log_text and "://" not in log_text and TS_IP not in log_text
      and LAN1 not in log_text and "tailnet-demo" not in log_text and "Office-Mac" not in log_text)
check("no token is in any answer given to the page", all(t not in o for o in outputs for t in tokens), "a token leaked")
check("…not even as a field named token or its hash", all('"token' not in o and ES.hash_token(tokens[0]) not in o for o in outputs))

print("the guide's buttons: even_panel_open takes four fixed ids and nothing else")
opened, started = [], []
good_opener = lambda url: (opened.append(url), json.dumps({"success": True}))[1]
fake_popen = lambda argv, **kw: started.append(list(argv))
check("download / ios / admin_dns open their fixed URL through the app's opener",
      [EP.open_target(w, good_opener) for w in ("download", "ios", "admin_dns")] == [{"ok": True}] * 3
      and opened == ["https://tailscale.com/download", "https://apps.apple.com/app/tailscale/id1470499037", "https://login.tailscale.com/admin/dns"], opened)
check("app on macOS: `open -a Tailscale`", EP.open_target("app", good_opener, fake_popen, "Darwin") == {"ok": True}
      and started == [["/usr/bin/open", "-a", "Tailscale"]], started)
started.clear()
check("app on Windows: the installed app's exe, or a clear error when it is not there",
      EP.open_target("app", good_opener, fake_popen, "Windows", lambda p: p.endswith("tailscale-ipn.exe")) == {"ok": True}
      and started and started[0][0].endswith("tailscale-ipn.exe")
      and EP.open_target("app", good_opener, fake_popen, "Windows", NO_APP)["code"] == "no_app"
      and EP.open_target("app", good_opener, fake_popen, "Linux")["code"] == "no_app")
opened.clear(); started.clear()
bad = ["", "app ", "APP", "https://evil.example.invalid/", "http://" + TAILNET, "../x", "download;ios", None, 7, ["app"], {"x": 1}, "open", "tailscale"]
res = [EP.open_target(b, good_opener, fake_popen, "Darwin") for b in bad]
check("anything else is refused and opens or starts nothing", all(r["ok"] is False and r["code"] == "bad_target" for r in res) and not opened and not started, res)
check("a failing opener or a failing launch is an error, not a crash",
      EP.open_target("ios", lambda u: json.dumps({"success": False}))["code"] == "open_failed"
      and EP.open_target("ios", lambda u: "not json")["code"] == "open_failed"
      and EP.open_target("app", good_opener, lambda *a, **k: (_ for _ in ()).throw(OSError("x")), "Darwin")["code"] == "open_failed")
check("the ids are exactly download, ios, admin_dns, app", sorted(EP.OPEN_IDS) == ["admin_dns", "app", "download", "ios"])
api_opened = []
api.open_url = lambda url: (api_opened.append(url), json.dumps({"success": True}))[1]
check("through the api: a fixed id opens the fixed URL; a URL passed as the id opens nothing",
      json.loads(api.even_panel_open("download")) == {"ok": True} and api_opened == ["https://tailscale.com/download"]
      and json.loads(api.even_panel_open("https://tailscale.com/download"))["code"] == "bad_target" and api_opened == ["https://tailscale.com/download"])
js_src = (HERE / "web" / "even_panel.js").read_text(encoding="utf-8")
check("the page's QR link is the same App Store URL as the fixed one", f"IOS_URL = '{EP.OPEN_URLS['ios']}'" in js_src)
check("the page never passes a URL to even_panel_open (only data-open ids)", "even_panel_open', o.dataset.open" in js_src
      and not re.search(r"even_panel_open['\"],\s*['\"]http", js_src))
check("state carries the Tailscale block", json.loads(api.even_panel_state(False)).get("tailscale") in (None, {"state": "running", "magicdns": True},
      {"state": "stopped", "magicdns": False}, {"state": "missing", "magicdns": False}, {"state": "needs_login", "magicdns": False}))

print("no way to the panel's methods from outside the app's own window")
METHODS = sorted(n for n in dir(api_even.EvenApiMixin) if n.startswith("even_panel_"))
public = sorted(n for n in vars(api_even.EvenApiMixin) if not n.startswith("_") and callable(vars(api_even.EvenApiMixin)[n]))
check("the public methods of the mixin are exactly the panel's nine (even_panel_open among them)",
      public == METHODS and len(METHODS) == 9 and "even_panel_open" in METHODS, public)
allowed_files = {"api_even.py", "even_panel.py"}
hits = []
for p in sorted(HERE.glob("*.py")):
    if p.name.startswith(("tests_", "test_")) or p.name in allowed_files:
        continue
    text = p.read_text(encoding="utf-8")
    if any(m in text for m in METHODS) or "even_panel" in text:
        hits.append(p.name)
check("no other Python module (the sfctl dispatcher, the command-file RPC, the local HTTP API, Frame Link, A2A, the phone and office "
      "lists, the bridges) names the panel module or any of its methods", not hits, hits)
sfctl_src = (HERE / "api_remote.py").read_text(encoding="utf-8")
check("_execute_sfctl has no branch for the panel (no `even` command at all)", "even_panel" not in sfctl_src and not re.search(r"cmd == [\"']even", sfctl_src))
import link_office  # noqa: E402
check("the office / phone asset allow list has nothing of it", not any("even" in k for k in link_office.ASSETS))
web_hits = [p.name for p in (HERE / "web").iterdir() if p.suffix in (".js", ".html") and p.name != "even_panel.js"
            and any(m in p.read_text(encoding="utf-8") for m in METHODS)]
check("only web/even_panel.js calls them (not the office page or any file served to a phone or a paired computer)", not web_hits, web_hits)
check("main.py exposes the methods only through the mixin (it defines none of them)",
      not any(m in (HERE / "main.py").read_text(encoding="utf-8") for m in METHODS))

srv.shutdown()
srv.server_close()
print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)
