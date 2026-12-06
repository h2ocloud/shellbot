"""even_panel — what the settings panel of the Even Realities endpoint shows and does (api_even.py is the thin door).

Leaf module (stdlib, `even_agent`, `even_store`). Everything here answers the page with plain facts: the endpoint's
status, the URLs the glasses' app can use, the connections (name, mode, bots, last use) and the result of an action.
A token is never in an answer, not even masked: it goes from the Keychain (or the 0600 file) straight to the
clipboard (`even_store.copy_to_clipboard`), and when there is no clipboard tool the answer is an error that says so.
Log lines carry a connection id and an outcome only: no token, URL or address.

`snapshot` builds one answer; the actions return `{"ok": bool, "code": ..., "error": ...}`. The tests pass a fake
clipboard (they replace `even_store.copy_to_clipboard` / `clipboard_available`), fake command output (`run`) and a
temp state folder. Docs: docs/even-agent.md.
"""
import json
import os
import platform as _platform
import shutil
import subprocess
import threading
import time

import even_agent
import even_store

URL_PATH = "/v1/chat/completions"
FACTS_TTL_S = 10.0               # the address commands (tailscale, ifconfig, scutil) are not run on every refresh
_FACTS = {"at": None, "data": None}
_FACTS_LOCK = threading.Lock()

RESERVED_DISPLAY = ("Even Agent", "Even AI", "Muse", "Grok Bot", "Hark Pro", "Dot")     # even_store.RESERVED_NAMES as the Even app spells them
NAME_CODES = (("must not be empty", "name_empty"), ("longer than", "name_long"), ("does not accept that name", "name_reserved"),
              ("already exists", "name_taken"))


# ── Tailscale: installed? signed in? up? ───────────────────────────────────
STATUS_TIMEOUT_S = 3
TS_APPS = ("/Applications/Tailscale.app", r"C:\Program Files\Tailscale", r"C:\Program Files (x86)\Tailscale")
TS_WIN_APPS = (r"C:\Program Files\Tailscale\tailscale-ipn.exe", r"C:\Program Files (x86)\Tailscale\tailscale-ipn.exe")
OPEN_URLS = {"download": "https://tailscale.com/download",
             "ios": "https://apps.apple.com/app/tailscale/id1470499037",
             "admin_dns": "https://login.tailscale.com/admin/dns"}
OPEN_IDS = tuple(OPEN_URLS) + ("app",)


def tailscale_state(run=subprocess.run, which=shutil.which, exists=os.path.exists) -> dict:
    """{state, magicdns}. state: missing (no CLI, no app) | stopped (installed, but `status --json` fails or the backend is
    Stopped / NoState / Starting) | needs_login (NeedsLogin / NeedsMachineAuth) | running (Running with a Tailscale address).
    Only the state and the MagicDNS flag leave this function: never the tailnet name, the account or the peers."""
    clis = even_agent._tailscale_clis(which, exists)
    if not clis and not any(exists(p) for p in TS_APPS):
        return {"state": "missing", "magicdns": False}
    for cli in clis:
        try:
            r = run([cli, "status", "--json"], capture_output=True, text=True, timeout=STATUS_TIMEOUT_S)
            data = json.loads(getattr(r, "stdout", "") or "")
            backend = str((data or {}).get("BackendState") or "")
            me = (data or {}).get("Self") or {}
            ips = [str(x) for x in (me.get("TailscaleIPs") or [])]
            magic = bool(str((data or {}).get("MagicDNSSuffix") or "").strip() and str(me.get("DNSName") or "").strip())
        except Exception:
            continue
        if backend in ("NeedsLogin", "NeedsMachineAuth"):
            return {"state": "needs_login", "magicdns": False}
        if backend == "Running" and any(even_agent.is_tailscale_ip(ip) for ip in ips):
            return {"state": "running", "magicdns": magic}
        return {"state": "stopped", "magicdns": False}
    return {"state": "stopped", "magicdns": False}


def _fail(error, code="error", **extra) -> dict:
    return dict({"ok": False, "code": code, "error": str(error)}, **extra)


def open_target(which, open_url, popen=subprocess.Popen, platform=None, exists=os.path.exists) -> dict:
    """The panel's links and buttons. `which` is one of OPEN_IDS; the URL or the action is fixed here, never taken from the page.
    `open_url(url)` is the app's own opener (it answers a JSON string); `popen` starts the Tailscale app."""
    which = which if isinstance(which, str) else ""
    if which in OPEN_URLS:
        try:
            ok = json.loads(open_url(OPEN_URLS[which])).get("success") is True
        except Exception:
            ok = False
        return {"ok": True} if ok else _fail("could not open the page", "open_failed")
    if which != "app":
        return _fail("unknown target", "bad_target")
    system = platform or _platform.system()
    try:
        if system == "Darwin":
            popen(["/usr/bin/open", "-a", "Tailscale"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif system == "Windows":
            exe = next((p for p in TS_WIN_APPS if exists(p)), None)
            if exe is None:
                return _fail("the Tailscale app was not found", "no_app")
            popen([exe], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            return _fail("this computer has no Tailscale app to open", "no_app")
    except Exception:
        return _fail("could not open the Tailscale app", "open_failed")
    return {"ok": True}


# ── this computer's addresses ──────────────────────────────────────────────
def gather(run=subprocess.run, which=shutil.which, platform=None) -> dict:
    """{ts_ip, ts_name, lan_ips, lan_name, tailscale}: what is true of this computer's network right now (None / [] when not)."""
    ts_ip, ts_name = even_agent.resolve_tailscale_ip(run, which), even_agent.tailscale_dns_name(run, which)
    ts = tailscale_state(run, which)
    if ts["state"] == "stopped" and ts_ip:
        ts = {"state": "running", "magicdns": bool(ts_name)}      # the CLI would not say (App Store build, timeout) but the address is up
    return {"ts_ip": ts_ip, "ts_name": ts_name, "lan_ips": even_agent.private_lan_ips(run),
            "lan_name": even_agent.local_host_name(run, platform), "tailscale": ts}


def net_facts(force=False, now=time.monotonic) -> dict:
    with _FACTS_LOCK:
        if force or _FACTS["data"] is None or now() - _FACTS["at"] >= FACTS_TTL_S:
            _FACTS["data"], _FACTS["at"] = gather(), now()
        return dict(_FACTS["data"])


def _read_addrs(sd) -> list:
    """[(host, port)] the running endpoint wrote (the Tailscale address first)."""
    try:
        lines = even_agent.addr_file(sd).read_text(encoding="utf-8").split()
    except OSError:
        return []
    out = []
    for line in lines:
        host, _, port = line.rpartition(":")
        if host and port.isdigit():
            out.append((host, int(port)))
    return out


def candidates(facts: dict, port: int, bound: list, running: bool, lan_on: bool) -> list:
    """One row per address the glasses' app could use: {id, kind, host, url, state}. `bound` is the list of addresses the
    endpoint is listening on. state: usable | lan_off (a LAN row while the LAN switch is off) | down."""
    bound = set(bound)
    rows = []

    def add(row_id, kind, host, state):
        rows.append({"id": row_id, "kind": kind, "host": host, "url": f"http://{host}:{port}{URL_PATH}", "state": state})

    ts_ip = facts.get("ts_ip")
    ts_ok = bool(running and ts_ip and ts_ip in bound)
    if ts_ip:
        add("ts_ip", "ts_ip", ts_ip, "usable" if ts_ok else "down")
    if facts.get("ts_name"):
        add("ts_name", "ts_name", facts["ts_name"], "usable" if ts_ok else "down")
    lan_bound = False
    for ip in facts.get("lan_ips") or []:
        ok = bool(running and ip in bound)
        lan_bound = lan_bound or ok
        add("lan_ip:" + ip, "lan_ip", ip, "lan_off" if not lan_on else ("usable" if ok else "down"))
    if facts.get("lan_name"):
        add("lan_name", "lan_name", facts["lan_name"], "lan_off" if not lan_on else ("usable" if lan_bound else "down"))
    return rows


def status(on: bool, running: bool, facts: dict, port: int, bound: list) -> dict:
    """{state: running|stopped, reason: ''|off|no_tailscale|cannot_bind, port, tailscale, lan}: the words are the page's."""
    lan = any(even_agent.is_private_lan_ip(h) for h in bound)
    ts = bool(facts.get("ts_ip") and facts["ts_ip"] in bound)
    if on and running:
        return {"state": "running", "reason": "", "port": port, "tailscale": ts, "lan": lan}
    reason = "off" if not on else ("no_tailscale" if not facts.get("ts_ip") else "cannot_bind")
    return {"state": "stopped", "reason": reason, "port": port, "tailscale": False, "lan": False}


# ── the connections ────────────────────────────────────────────────────────
def _connection_rows(store, cfg) -> list:
    bots = even_store.local_bots(cfg)

    def label(entry):
        if str(entry).startswith("tab:"):
            return str(entry)
        return str((bots.get(entry) or {}).get("label") or entry)

    out = []
    for r in store.load():
        mode = "live" if (r.get("mode") or ("readonly" if r.get("target") else "live")) == "live" else "readonly"
        roles = list(r.get("allow") or []) if mode == "live" else ([r["target"]] if r.get("target") else [])
        out.append({"id": r["id"], "name": str(r.get("name", "")), "mode": mode, "allow": [{"role": x, "label": label(x)} for x in roles],
                    "last_used": int(r.get("last_used") or 0)})
    return out


def snapshot(sd=None, cfg=None, facts=None, running=None) -> dict:
    """The whole panel in one answer. `running` (bool) replaces the process check (tests)."""
    sd = even_store.state_dir(sd)
    cfg = cfg if cfg is not None else even_store.read_config()
    on = (cfg.get("settings") or {}).get("experimental_even_agent") is True
    st = even_agent.load_settings(cfg)
    facts = facts if facts is not None else net_facts()
    addrs = _read_addrs(sd)
    if running is None:
        running = bool(on and addrs and even_agent.running_instance(sd))
    port = addrs[0][1] if (running and addrs) else st["port"]
    bound = [h for h, _ in addrs] if running else []
    store = even_store.Store(sd)
    return {"on": on, "lan": st["lan"], "tailscale": facts.get("tailscale"), "status": status(on, running, facts, port, bound),
            "urls": candidates(facts, port, bound, running, st["lan"]),
            "connections": _connection_rows(store, cfg),
            "bots": [{"role": r, "label": str(e.get("label") or r)} for r, e in even_store.local_bots(cfg).items()],
            "reserved": list(RESERVED_DISPLAY),
            "clipboard": even_store.clipboard_available()}


# ── actions ────────────────────────────────────────────────────────────────
def _log(sd, line: str) -> None:
    try:
        even_agent.Log(even_store.state_dir(sd) / "even_agent.log").write("panel " + line)
    except Exception:
        pass


def _name_code(text: str) -> str:
    return next((code for needle, code in NAME_CODES if needle in text), "error")


def _no_clip() -> dict:
    return _fail("no clipboard tool found on this computer, so the token cannot be copied", "no_clipboard")


def set_lan(on: bool, update, sd=None) -> dict:
    """`even_agent.lan` in config.json; `update` is the app's `update_config`. The endpoint reads it again within seconds."""
    on = on is True

    def _do(cfg):
        block = dict(cfg.get("even_agent") or {})
        block["lan"] = on
        cfg["even_agent"] = block
    try:
        update(_do)
    except Exception:
        return _fail("could not save the setting")
    _log(sd, f"lan {'on' if on else 'off'}")
    return {"ok": True, "lan": on}


def copy_url(url_id: str, sd=None, facts=None) -> dict:
    """Copy one of the listed URLs. Only an id the panel listed is accepted, so this cannot copy anything else."""
    snap = snapshot(sd, facts=facts)
    row = next((r for r in snap["urls"] if r["id"] == str(url_id)), None)
    if row is None:
        return _fail("no such address any more", "gone")
    if not even_store.copy_to_clipboard(row["url"]):
        return _fail("could not copy", "copy_failed")
    return {"ok": True}


def copy_token(conn_id: str, sd=None) -> dict:
    if not even_store.clipboard_available():
        return _no_clip()
    store = even_store.Store(sd)
    row = store.find(conn_id)
    if row is None:
        return _fail("no such connection", "gone")
    token = even_store.read_token(store.dir, row["id"])
    if not token:
        _log(sd, f"copy-token conn={row['id']} no-token")
        return _fail("no token is stored for this connection; regenerate it", "no_token")
    ok = even_store.copy_to_clipboard(token)
    _log(sd, f"copy-token conn={row['id']} {'ok' if ok else 'failed'}")
    return {"ok": True} if ok else _fail("could not copy", "copy_failed")


def regenerate(conn_id: str, sd=None) -> dict:
    if not even_store.clipboard_available():
        return _no_clip()
    try:
        row, token = even_store.regenerate_token(conn_id, sd)
    except ValueError as exc:
        return _fail(exc, "gone")
    except Exception:
        return _fail("could not save the new token", "save_failed")
    ok = even_store.copy_to_clipboard(token)
    _log(sd, f"regenerate conn={row['id']} {'ok' if ok else 'copy-failed'}")
    return {"ok": True} if ok else _fail("the new token is saved but could not be copied; press Copy token", "copy_failed", saved=True)


def create(name: str, mode: str, allow, sd=None, cfg=None) -> dict:
    """A new connection, then its token on the clipboard. `allow`: local bot roles (readonly: exactly one)."""
    if not even_store.clipboard_available():
        return _no_clip()
    roles = [str(x) for x in (allow or [])]
    mode = "readonly" if mode == "readonly" else "live"
    if not roles:
        return _fail("pick at least one bot", "no_bots")
    if mode == "readonly" and len(roles) != 1:
        return _fail("a read-only connection takes exactly one bot", "one_bot")
    try:
        row, token = even_store.create_connection(name, roles[0] if mode == "readonly" else None, sd, cfg=cfg, mode=mode,
                                                  allow=roles if mode == "live" else None)
    except ValueError as exc:
        return _fail(exc, _name_code(str(exc)))
    except Exception:
        return _fail("could not save the connection", "save_failed")
    ok = even_store.copy_to_clipboard(token)
    _log(sd, f"create conn={row['id']} {mode} {'ok' if ok else 'copy-failed'}")
    out = {"ok": True, "id": row["id"]} if ok else _fail("created, but the token could not be copied; press Copy token",
                                                          "copy_failed", id=row["id"], saved=True)
    return out


def set_bots(conn_id: str, allow, sd=None, cfg=None) -> dict:
    """Replace the bots a connection may reach (a live one's allow list, a read-only one's single target)."""
    store = even_store.Store(sd)
    row = store.find(conn_id)
    if row is None:
        return _fail("no such connection", "gone")
    roles = [str(x) for x in (allow or [])]
    if not roles:
        return _fail("pick at least one bot", "no_bots")
    try:
        if (row.get("mode") or ("readonly" if row.get("target") else "live")) == "live":
            keep = [e for e in (row.get("allow") or []) if str(e).startswith("tab:")]      # a tab entry made in a terminal stays
            even_store.set_allow(row["id"], roles + keep, sd, cfg)
        else:
            if len(roles) != 1:
                return _fail("a read-only connection takes exactly one bot", "one_bot")
            role = even_store.resolve_bot(roles[0], cfg)
            if role is None:
                raise ValueError("the target must be one of this computer's bots")
            store.update(row["id"], target=role, session_id="")
    except ValueError as exc:
        return _fail(exc, "bad_bot")
    _log(sd, f"bots conn={row['id']} ok")
    return {"ok": True}


def remove(conn_id: str, sd=None) -> dict:
    store = even_store.Store(sd)
    row = store.find(conn_id)
    if row is None:
        return _fail("no such connection", "gone")
    even_store.remove_connection(row["id"], sd)
    _log(sd, f"remove conn={row['id']} ok")
    return {"ok": True}
