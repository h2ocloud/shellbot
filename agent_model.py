"""
agent_model — which model a roster role runs on: what each CLI takes, the pin, the check.

The problem this solves, from a real fan-out: a group send opened a worker tab,
the account had no credits for the model that tab defaulted to, and the CLI
stopped on a chooser. The message sat behind a dialog nobody was watching. Worse
than the stall is the silent version of it — the tab quietly falls back to a
different model and you never learn which one answered you.

The shape that fixes it is also the shape that is useful on purpose: **the tab
that dispatches should be the strong model, and the workers it opens need not
be.** A roster role pins its own model, so the split is a decision recorded in
config rather than an accident of whatever the CLI picked today.

Each provider spells the flag differently, and a provider we do not recognise is
left alone — appending a flag a CLI does not understand turns a working launch
into a startup error, which is a far worse failure than an unpinned model.

The other silent failure was a model typed by hand: a key the CLI does not know
(`sonet`, `Sonnet 4.5`) is stored, pinned on the command line, and the tab runs on
something else, or does not start. So the page offers the table below as a list,
and what is typed instead is checked here (`check`) before it is saved. The check
never starts a CLI: it compares the key with the table and with the shapes of the
ids that table's families come in.

**When a new model ships, this table is the one place to change** (docs/bots.md,
"Updating the model list"): add `("key", "Label")` to the provider's `models`. The
picker, the check, the phone's `choices.models` and the pin all follow from it.
"""

import difflib
import functools
import json
import os
import re
import shlex
import shutil

import launch_cmd
import pi_sync
import sf_config
from sf_log import _dlog

# The list is what the picker offers, never a restriction on the CLI: a model released tomorrow
_TABLE = {
    "claude": {
        "flag": "--model",
        "models": [("opus", "Opus"), ("sonnet", "Sonnet"), ("haiku", "Haiku"), ("fable", "Fable")],
        "also": ("opusplan",),
        "suffix": r"(?:\[1m\])?",
        "ids": (r"claude-(?:<keys>)-\d+(?:-\d+)?(?:-\d{8})?",
                r"claude-\d+(?:-\d+)?-(?:<keys>)(?:-\d{8})?"),
    },
    "codex": {
        "flag": "-m",
        "models": [("gpt-5.5", "GPT-5.5"), ("gpt-5.4", "GPT-5.4"), ("gpt-5.4-mini", "GPT-5.4 mini"), ("gpt-5.3-codex", "GPT-5.3 Codex"),
                   ("gpt-5.2", "GPT-5.2")],
        "ids": (r"gpt-\d+(?:\.\d+)?(?:-[a-z0-9]+(?:\.\d+)?)*",
                r"o\d+(?:-[a-z0-9]+)*",
                r"codex-[a-z0-9]+(?:[.\-][a-z0-9]+)*"),
    },
    "opencode": {
        "flag": "--model",
        "models": [],
        "ids": (r"[a-z0-9][a-z0-9_.\-]*/[A-Za-z0-9][\w.:/\-]*",),
    },
    "grok": {
        "flag": "-m",
        "models": [("grok-4.7", "Grok 4.7"), ("grok-4.7-build-fast", "Grok 4.7 Build Fast"), ("grok-4.6", "Grok 4.6")],
        "ids": (r"grok-[a-z0-9]+(?:[.\-][a-z0-9]+)*",),
    },
    # and without this entry those tokens decided the provider, so pinning a model
    "pi": {
        "flag": "--model",
        "models": [],
        "ids": (r"[A-Za-z0-9][\w.:\-]*",),
    },
    "cursor": {
        "flag": "--model",
        "models": [("composer-2.5", "Composer 2.5")],
        "also": ("auto",),
        "ids": (r"composer-\d+(?:\.\d+)*",
                r"(?:gpt|claude|sonnet|opus|haiku|gemini)(?:-[a-z0-9.]+)+",
                r"(?:grok|o\d+)(?:-[a-z0-9.]+)*"),
    },
}

PROVIDERS = {name: (spec["flag"], [k for k, _ in spec["models"]]) for name, spec in _TABLE.items()}

MODEL_MAX = 80
KEY_MAX = 300                      # a pi `provider/id` key may outgrow MODEL_MAX: the id part is what is limited
_SHAPE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+=,\[\]\-]*")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _program(cmd: str) -> str:
    """The program a command runs (its basename), past a `cd …&&` / env prefix."""
    try:
        tokens = shlex.split(launch_cmd.split_prefix(cmd or "")[1])
    except ValueError:
        return ""
    return tokens[0].rsplit("/", 1)[-1] if tokens else ""


def provider_of(cmd: str) -> str:
    """Which CLI a launch command runs, by the first recognisable token.

    Wrappers matter here: `sf-codex` and `sf-opencode-home` are shell scripts
    that launch a CLI, so the name is matched as a prefix rather than exactly.
    pi only by the program itself (`pi`, `sf-pi…`): "pi-" is too common a start
    for a folder or file in the rest of a command."""
    prog = _program(cmd)
    if prog == "pi" or prog.startswith("sf-pi"):
        return "pi"
    try:
        tokens = shlex.split(cmd or "")
    except ValueError:
        tokens = (cmd or "").split()
    for tok in tokens:
        base = tok.rsplit("/", 1)[-1]
        for name in PROVIDERS:
            if name == "pi":
                continue
            if base == name or base.startswith(f"sf-{name}") or base.startswith(f"{name}-"):
                return name
    return ""


LAUNCHER_PEEK = 64 * 1024
_PI_CACHE = {"key": None, "models": []}
_PI_OVERLAY = {"key": None, "overlay": {}}
_PROVIDER_FLAG = re.compile(r"--provider(?:=|\s+)[\"']?([A-Za-z0-9][\w.\-]*)")
_PI_PROVIDER_ARG = re.compile(r"(?:^|\s)--provider(?:=|\s+)(?:\"[^\"]*\"|'[^']*'|\S+)")
PI_REFRESH_HOURS = 6


def _pi_dir() -> str:
    return pi_sync.pi_dir()


def _sig(path: str):
    """(path, mtime_ns, size): a file read again only when this changes; None when it is not there."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (path, st.st_mtime_ns, st.st_size)


def pi_models() -> list:
    """[(provider, id)] that pi's models.json defines, in its order (hidden ones included: a hidden id is only
    left out of the picker); [] when there is none. Only provider names and ids are taken: the file also holds
    each provider's key, and nothing else from it is kept, shown or logged. Read again only when the file's
    (mtime_ns, size) changes."""
    key = _sig(os.path.join(_pi_dir(), "models.json"))
    if key is None:
        return []
    if _PI_CACHE["key"] == key:
        return _PI_CACHE["models"]
    out = []
    try:
        with open(key[0], encoding="utf-8") as f:
            providers = (json.load(f) or {}).get("providers") or {}
        for prov, spec in providers.items() if isinstance(providers, dict) else ():
            for m in (spec.get("models") or []) if isinstance(spec, dict) else ():
                mid = m.get("id") if isinstance(m, dict) else None
                if isinstance(mid, str) and len(mid) <= MODEL_MAX and _SHAPE.fullmatch(mid) and (str(prov), mid) not in out:
                    out.append((str(prov), mid))
    except (OSError, ValueError, AttributeError):
        out = []
    _PI_CACHE.update(key=key, models=out)
    return out


def pi_overlay() -> dict:
    """The local overlay (models.overlay.json, docs/ai-skill.md "sfctl pi-sync"): {key: {name, reasoning, input,
    hidden}}; {} when there is none. A broken one counts as none and the reason is logged once (a code, never the
    file's content); `sfctl pi-sync` refuses it instead."""
    key = _sig(pi_sync.overlay_path())
    if key is None:
        _PI_OVERLAY.update(key=None, overlay={})
        return {}
    if _PI_OVERLAY["key"] == key:
        return _PI_OVERLAY["overlay"]
    try:
        ov = pi_sync.load_overlay(key[0])
    except pi_sync.ConfigError as e:
        _dlog("pi", f"models.overlay.json ignored: {e.code}")
        ov = {}
    _PI_OVERLAY.update(key=key, overlay=ov)
    return ov


def pi_hidden(provider: str, mid: str) -> bool:
    return pi_sync.overlay_for(pi_overlay(), provider, mid).get("hidden") is True


def pi_key(provider: str, mid: str) -> str:
    """The picker's key for a pi model: pi's own `provider/id`."""
    return f"{provider}/{mid}"


def pi_resolve(model: str) -> list:
    """[(provider, id, qualified)] the (provider, id) pairs models.json defines that *model* can mean: first those
    whose `provider/id` it is exactly (qualified), then those whose id it is (a bare id, how older pins are
    stored). Whole-string comparisons against the known pairs, never a split at the first `/`: an id may contain
    one (`vendor/model`), and so may a provider. pi decides the same way: the named provider first."""
    pairs = pi_models()
    out = [(p, i, True) for p, i in pairs if pi_key(p, i) == model]
    return out + [(p, i, False) for p, i in pairs if i == model]


def pi_label(provider: str, mid: str) -> str:
    return f"{pi_sync.overlay_for(pi_overlay(), provider, mid).get('name') or mid} · {provider}"


def _pi_allowed(cmd: str, model: str) -> list:
    """pi_resolve(model) narrowed to the provider *cmd* starts on (all of them when it names none)."""
    prov = pi_provider(cmd)
    return [c for c in pi_resolve(model) if not prov or c[0] == prov]


def picker_key(cmd: str, model: str) -> str:
    """The key the picker lists for a stored model, so a pin stored as a bare id shows as its row. Only pi differs:
    its rows are `provider/id`. A bare id that two providers have, on a command that names none, stays as it is
    (nothing says which row it means: pi takes the one that has credentials)."""
    model = ("" if model is None else str(model)).strip()
    if not model or provider_of(cmd) != "pi":
        return model
    cands = _pi_allowed(cmd, model)
    q = [c for c in cands if c[2]]
    pick = q or cands
    return pi_key(pick[0][0], pick[0][1]) if len({(c[0], c[1]) for c in pick}) == 1 else model


_CODEX_CACHE = {"key": None, "models": []}


def _codex_dir() -> str:
    return os.path.expanduser(os.environ.get("CODEX_HOME") or "~/.codex")


def _global_codex_ref() -> str:
    try:
        with open(sf_config.config_file(), encoding="utf-8") as f:
            cfg = json.load(f) or {}
        return str(((cfg.get("accounts") or {}).get("global") or {}).get("codex") or "").strip()
    except (OSError, ValueError, AttributeError, TypeError):
        return ""


_SETTINGS = {"key": None, "settings": {}}


def _setting(name: str, default=False):
    """settings.<name> of config.json, read directly (this module never imports main); *default* when the file is
    missing or unreadable. Parsed again only when the file's (mtime_ns, size) changes: the picker's list is asked
    for every second for a shown tab."""
    key = _sig(str(sf_config.config_file()))
    if key is None:
        return default
    if _SETTINGS["key"] != key:
        try:
            with open(key[0], encoding="utf-8") as f:
                st = (json.load(f) or {}).get("settings") or {}
            st = st if isinstance(st, dict) else {}
        except (OSError, ValueError, AttributeError, TypeError):
            st = {}
        _SETTINGS.update(key=key, settings=st)
    return _SETTINGS["settings"].get(name, default)


def _codex_dirs(account_ref=None) -> list:
    """Profile first, then the process override, then the user's default home."""
    dirs = []
    ref = account_ref or _global_codex_ref()
    if ref:
        dirs.append(str(sf_config.config_dir() / "account-profiles" / "codex" / ref))
    dirs.extend([_codex_dir(), os.path.expanduser("~/.codex")])
    out = []
    for directory in dirs:
        directory = os.path.realpath(os.path.expanduser(directory))
        if directory not in out:
            out.append(directory)
    return out


def _codex_cache_path(account_ref=None) -> str:
    for directory in _codex_dirs(account_ref):
        path = os.path.join(directory, "models_cache.json")
        if os.path.isfile(path):
            return path
    return ""


def codex_models(account_ref=None) -> list:
    """[{"key", "label", "listed"}] from Codex's own models_cache.json, the file its /model menu is
    drawn from (Codex fetches it for the signed-in account), in Codex's order. With no explicit ref,
    the signed-in global account profile is preferred, then CODEX_HOME, then ~/.codex; an account_ref
    reads that profile first. [] when there is none.
    `listed` False: Codex keeps it off its menu, as it did gpt-5.5 for ChatGPT accounts (reported: the
    picker offered only gpt-5.5, which the account then refused). Only slug, display_name, visibility
    and priority are read. Read again only when the file changes. It lists, it never refuses: the
    cache can lag a Codex release, and a launcher may pin a model it does not name yet."""
    path = _codex_cache_path(account_ref)
    if not path:
        return []
    try:
        key = (path, os.path.getmtime(path))
    except OSError:
        return []
    if _CODEX_CACHE["key"] == key:
        return _CODEX_CACHE["models"]
    out, seen = [], set()
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f) or {}
        rows = [m for m in ((data.get("models") if isinstance(data, dict) else None) or []) if isinstance(m, dict)]
        rank = lambda m: m.get("priority") if isinstance(m.get("priority"), (int, float)) else float("inf")  # noqa: E731
        for m in sorted(rows, key=rank):
            slug = m.get("slug")
            if not isinstance(slug, str) or len(slug) > MODEL_MAX or not _SHAPE.fullmatch(slug) or slug in seen:
                continue
            seen.add(slug)
            name = m.get("display_name")
            out.append({"key": slug, "label": (name.strip()[:60] if isinstance(name, str) and name.strip() else slug),
                        "listed": m.get("visibility") == "list"})
    except (OSError, ValueError, AttributeError, TypeError):
        out = []
    _CODEX_CACHE.update(key=key, models=out)
    return out


def launcher_head(exe: str):
    """The first bytes of a launcher script found on PATH (or at its path), or None when it cannot
    be read. Read for the flags it gives its CLI; never shown."""
    path = shutil.which(exe) or (exe if os.path.isfile(os.path.expanduser(exe)) else "")
    if not path:
        return None
    try:
        with open(os.path.expanduser(path), "rb") as f:
            return f.read(LAUNCHER_PEEK)
    except OSError:
        return None


def pi_provider(cmd: str) -> str:
    """The provider a pi command starts on: its own `--provider`, else its launcher's; "" when
    neither says (pi's default)."""
    try:
        tokens = shlex.split(launch_cmd.split_prefix(cmd or "")[1])
    except ValueError:
        return ""
    for i, t in enumerate(tokens):
        if t.startswith("--provider="):
            return t.split("=", 1)[1]
        if t == "--provider" and i + 1 < len(tokens):
            return tokens[i + 1]
    if not tokens or tokens[0].rsplit("/", 1)[-1] == "pi":
        return ""
    head = launcher_head(tokens[0])
    if not head or b"\0" in head:
        return ""
    m = _PROVIDER_FLAG.search(head.decode("utf-8", "replace"))
    return m.group(1) if m else ""


def _pi_keys(cmd: str) -> list:
    """The picker keys (`provider/id`) a pi command may be pinned to: its provider's, or every one when it names none."""
    prov = pi_provider(cmd)
    return [pi_key(p, i) for p, i in pi_models() if not prov or p == prov]


def flag_for(cmd: str) -> str:
    return (PROVIDERS.get(provider_of(cmd)) or ("", []))[0]


# A flag's value as a shell reads it: quoted whole (`--model 'Opus 5.5'`, the way `apply` writes a value with a
# space), else one word. Read as `\S+` it was `'Opus`, and replacing it left `5.5'` behind: a quote never closed.
_VALUE = r"""(?:'[^']*'|"[^"]*"|\S+)"""


def current_model(cmd: str) -> str:
    """The model already pinned in a command, if any."""
    flag = flag_for(cmd)
    if not flag:
        return ""
    m = re.search(re.escape(flag) + r"[= ]+(" + _VALUE + ")", cmd or "")
    return m.group(1).strip("'\"") if m else ""


def apply(cmd: str, model: str) -> str:
    """Return *cmd* with *model* pinned; unchanged when the provider is unknown.

    Replaces an existing flag rather than appending a second one — two `--model`
    flags is a launch error on some CLIs and silently ambiguous on others.

    pi: a model given as `provider/id` (a key `pi_models()` defines) names its provider itself, so the
    command's own `--provider X` / `--provider=X` is dropped: a `--provider` beside a `provider/id` that
    says another one is a conflict, and `check()` has already refused a provider other than the one the
    command (or its launcher) starts on, so what is dropped is the same provider said twice. A bare id keeps
    the command as it was (`--model <id>` only, on the command's provider). Which of the two a string is
    is decided against the known pairs of the command's own provider (`_pi_allowed`), never by splitting
    at the first `/`: with a provider `vendor` that has `model-y` and `prov-a` that has `vendor/model-y`,
    `vendor/model-y` on `--provider prov-a` is the id, and keeps its `--provider`."""
    cmd = (cmd or "").strip()
    model = ("" if model is None else str(model)).strip()
    flag = flag_for(cmd)
    if not flag:
        return cmd
    stripped = re.sub(re.escape(flag) + r"[= ]+" + _VALUE + r"\s*", "", cmd).strip()
    if not model:
        return stripped
    if provider_of(cmd) == "pi" and any(c[2] for c in _pi_allowed(cmd, model)):
        stripped = _PI_PROVIDER_ARG.sub(" ", stripped).strip()
    return f"{stripped} {flag} {shlex.quote(model)}".strip()


def describe(cmd: str) -> str:
    """Short label for the UI: which CLI, on which model."""
    provider = provider_of(cmd) or "?"
    model = current_model(cmd)
    return f"{provider}／{model}" if model else provider


CUSTOM = "__custom__"


def label_of(provider: str, key: str, account_ref=None) -> str:
    """The name a person reads for a model key; the key itself when the table has no name for it. pi: the
    picker's label ("<name or id> · <provider>") for a key (or a bare id) that names one pair, else the key."""
    if provider == "pi":
        pairs = {(c[0], c[1]) for c in ([c for c in pi_resolve(key) if c[2]] or pi_resolve(key))}
        return pi_label(*next(iter(pairs))) if len(pairs) == 1 else key
    if provider == "codex":
        hit = next((m["label"] for m in codex_models(account_ref=account_ref) if m["key"] == key), "")
        if hit:
            return hit
    return next((lab for k, lab in (_TABLE.get(provider) or {}).get("models", []) if k == key), "") or key


def choices(provider: str, zh: bool = False, account_ref=None) -> list:
    """What a model picker for *provider* lists, as [{"key", "label"}]: "CLI default" first (key
    ""), then the table's models, and last "Other (custom)" (key CUSTOM, "custom": true: a text
    box, checked by `check`). A CLI that takes no model pin on its command line (Antigravity, a
    command ShellBot does not know) has only "CLI default": grey the field out. pi lists the models
    its models.json defines on this computer, one row per (provider, id): key "provider/id", label
    "<overlay name or id> · provider", the ids the overlay hides left out (a hidden id is still accepted by
    `check`: an old pin keeps working); Codex the ones its own menu lists
    (models_cache.json), the table only when Codex has no such file."""
    out = [{"key": "", "label": "CLI 預設" if zh else "CLI default"}]
    spec = _TABLE.get(provider)
    if not spec:
        return out
    if provider == "pi":
        if _setting("pi_sync_auto"):               # opt-in: a background sync when models.json is old (never on this thread)
            pi_sync.refresh_async(PI_REFRESH_HOURS, log=lambda m: _dlog("pi", m))
        for prov, mid in pi_models():
            if not pi_hidden(prov, mid):
                out.append({"key": pi_key(prov, mid), "label": pi_label(prov, mid), "id": mid, "provider": prov})
    listed = [m for m in codex_models(account_ref=account_ref) if m["listed"]] if provider == "codex" else []
    out += ([{"key": m["key"], "label": m["label"]} for m in listed] if listed
            else [{"key": k, "label": lab} for k, lab in spec["models"]])
    out.append({"key": CUSTOM, "label": "其他（自訂）" if zh else "Other (custom)", "custom": True})
    return out


@functools.lru_cache(maxsize=None)
def _shapes(provider: str):
    spec = _TABLE[provider]
    fams = "|".join(re.escape(k) for k, _ in spec["models"])
    suffix = spec.get("suffix", "")
    keys = [re.escape(k) for k in [k for k, _ in spec["models"]] + list(spec.get("also", ()))]
    pats = ([f"(?:{'|'.join(keys)}){suffix}"] if keys else []) + [p.replace("<keys>", fams) + suffix for p in spec["ids"]]
    return [re.compile(p) for p in pats]


def _kind(provider: str, model: str, account_ref=None) -> str:
    """"listed" (in the picker), "known" (a key or id shape the CLI takes), or ""."""
    cm = codex_models(account_ref=account_ref) if provider == "codex" else []
    listed = [m["key"] for m in cm if m["listed"]]
    if model in listed or (not listed and any(k == model for k, _ in _TABLE[provider]["models"])):
        return "listed"
    if any(m["key"] == model for m in cm):
        return "known"
    return "known" if any(p.fullmatch(model) for p in _shapes(provider)) else ""


def suggest(provider: str, model: str) -> str:
    """The listed key a mistyped one most likely meant ("" when none is close)."""
    spec = _TABLE.get(provider) or {}
    keys = [k for k, _ in spec.get("models", [])] + list(spec.get("also", ()))
    low = {k.lower(): k for k in keys}
    want = (model or "").strip().lower().replace(" ", "-")
    if want in low:
        return low[want]
    close = difflib.get_close_matches(want, list(low), n=1, cutoff=0.6)
    return low[close[0]] if close else ""


def _pi_menu_key(model: str) -> bool:
    """Whether *model* is a `provider/id` key the picker offers: exactly a pair models.json defines. Such a key
    passes the length/shape check (the limit is on the id, which pi_models already applies; a provider name may
    hold a character `_SHAPE` refuses), as long as it is one word and not absurd."""
    return len(model) <= KEY_MAX and not _CONTROL.search(model) and any(c[2] for c in pi_resolve(model))


def check(cmd: str, model: str, account_ref=None) -> dict:
    """Whether *model* can be pinned on *cmd*, without starting anything:
    {"ok", "code", "kind", "provider", "suggestion"}.
      ok, kind "default"   no model: the CLI's own
      ok, kind "listed"    one of the table's models
      ok, kind "known"     not in the picker, but a key or id shape this CLI takes
      code "model_fixed"   this command takes no model pin (Antigravity, an unknown command)
      pi: a model of the provider the command starts on, as this computer's models.json defines it, given
          as `provider/id` or as a bare id ("listed"; a bare id two providers have, on a command that
          names none, is ok too but carries `ambiguous`: their names); refused otherwise (`keys`: the
          `provider/id` it may take), since pi exits on one it cannot place. A provider models.json does
          not define (pi's built-in ones) takes any id shape ("known"). A `provider/id` key models.json
          defines is accepted however long the pair is: the limit is on the id (pi_sync.ID_MAX), not on the
          provider name, so a key the menu offers is never one this refuses.
      code "bad_model"     not one short word of letters, digits and . _ : / - [ ] (`suggestion` as below)
      code "unknown_model" a word the table does not know (`suggestion`: the likely one)
      codex: `hidden` true when Codex's own menu keeps that model off (models_cache.json): still ok,
          the editor warns that the account may refuse it
    Plain refusals: a model the check does not know is never saved, because the CLI would
    ignore it or refuse to start with it."""
    model = ("" if model is None else str(model)).strip()
    provider = provider_of(cmd)
    out = {"ok": True, "code": "", "kind": "default", "provider": provider, "suggestion": ""}
    if not model:
        return out
    if not provider:
        return dict(out, ok=False, code="model_fixed", kind="")
    if not (provider == "pi" and _pi_menu_key(model)) and (len(model) > MODEL_MAX or not _SHAPE.fullmatch(model)):
        return dict(out, ok=False, code="bad_model", kind="", suggestion=suggest(provider, model))
    if provider == "pi":
        prov, keys = pi_provider(cmd), _pi_keys(cmd)
        cands = _pi_allowed(cmd, model)
        if cands:
            if any(c[2] for c in cands) or len({c[0] for c in cands}) == 1:
                return dict(out, kind="listed")
            return dict(out, kind="listed", ambiguous=sorted({c[0] for c in cands}))
        if prov and prov not in {p for p, _ in pi_models()} and any(p.fullmatch(model) for p in _shapes("pi")):
            return dict(out, kind="known")
        want = {}
        for p_, i_ in pi_models():
            if not prov or p_ == prov:
                want[pi_key(p_, i_)] = pi_key(p_, i_)
                want.setdefault(i_, pi_key(p_, i_))
        close = difflib.get_close_matches(model, list(want), n=1, cutoff=0.6)
        return dict(out, ok=False, code="unknown_model", kind="", suggestion=want[close[0]] if close else "", keys=keys)
    kind = _kind(provider, model, account_ref=account_ref)
    if kind:
        hidden = provider == "codex" and any(m["key"] == model and not m["listed"]
                                            for m in codex_models(account_ref=account_ref))
        return dict(out, kind=kind, hidden=True) if hidden else dict(out, kind=kind)
    return dict(out, ok=False, code="unknown_model", kind="", suggestion=suggest(provider, model))


def pinned(cmd: str, model: str, account_ref=None) -> dict:
    """What a role's command will run on: the role's `model`, else the one already pinned in its
    command (pi: as its picker key, `picker_key`), and whether the check knows it. {"model", "label", "ok", "code", "kind", "provider", "suggestion"}.
    A stored key that fails the check is what the editor flags as "may not take effect"."""
    model = ("" if model is None else str(model)).strip() or current_model(cmd)
    res = check(cmd, model, account_ref=account_ref)
    model = picker_key(cmd, model)
    return dict(res, model=model, label=label_of(res["provider"], model, account_ref=account_ref) if model else "")


def _words(s) -> str:
    return " ".join(str(s or "").split()).lower()


def model_for_name(cmd: str, name: str, account_ref=None) -> str:
    """The model key a display name stands for on *cmd*'s CLI ("Opus 5.5" → `claude-opus-5-5`), "" when nothing
    maps it exactly. Only the mappings already here, read backwards, never a guess at the nearest:
      - the name a person reads for a key (`label_of`): the table's labels, Codex's own list, pi's rows
        ("model-b · local" → `local/model-b`); "Opus" → `opus`
      - a Claude model with a version, the way the model chip and the badge name it (agent_status._pretty_model:
        `claude-opus-5-5` → "Opus 5.5"): taken only when that id names back to the same words and `check` knows it.
        Not the family alias (`opus`), which means the newest Opus, not 5.5
    Case and spacing do not count; anything else in the name (a suffix, a third number) maps to nothing."""
    provider = provider_of(cmd)
    want = _words(name)
    if not provider or not want:
        return ""
    keys = [k for k, _ in (_TABLE.get(provider) or {}).get("models", [])]
    if provider == "codex":
        keys += [m["key"] for m in codex_models(account_ref=account_ref)]
    elif provider == "pi":
        keys += [pi_key(p, i) for p, i in pi_models()]
    hit = next((k for k in keys if _words(label_of(provider, k, account_ref=account_ref)) == want), "")
    if hit or provider != "claude":
        return hit
    m = re.fullmatch(r"([a-z]+) (\d+)(?:\.(\d+))?", want)
    if not m:
        return ""
    import agent_status          # the badge's id → name rule; here, not at the top: it fixes its folders when imported
    cand = f"claude-{m.group(1)}-{m.group(2)}" + (f"-{m.group(3)}" if m.group(3) else "")
    return cand if _words(agent_status._pretty_model(cand)) == want and check(cmd, cand)["ok"] else ""


def _rewritable(cmd: str) -> bool:
    """Whether a flag `apply` puts at the end of *cmd* reaches its CLI: one simple command after an optional
    `cd … &&` / env prefix. Not a CLI started by a shell's script (`zsh -lc '…'`: words after the script never
    reach it), nor a command with `;`, `&&`, `||`, a pipe, `&`, a redirect, a subshell or a comment, where the
    end is another program's (launch_cmd.claude_resume refuses those too)."""
    rest = launch_cmd.split_prefix(cmd or "")[1].replace("\\", "/")
    if not rest or launch_cmd.runs_in_shell(rest) or "\n" in rest or "`" in rest:
        return False
    try:
        lex = shlex.shlex(rest, posix=True, punctuation_chars=True)
        lex.whitespace_split, lex.commenters = True, ""
        tokens = list(lex)
    except ValueError:
        return False
    return bool(tokens) and not any(t.startswith("#") or all(c in "();<>|&" for c in t) for t in tokens)


def fix_name(cmd: str):
    """(cmd, note): *cmd* with a model pinned as its display name (`--model 'Opus 5.5'`) put back as the key it stands
    for (`model_for_name`), so a tab started again on it can start. A model the check knows, a name nothing maps,
    a command `apply` cannot extend safely (`_rewritable`): unchanged (the note says when a name was left)."""
    if not cmd or not _rewritable(cmd):
        return cmd, ""
    have = current_model(cmd)
    if not have or check(cmd, have)["ok"]:
        return cmd, ""
    key = model_for_name(cmd, have)
    if not key:
        return cmd, f"model {have!r} is not one this CLI takes, and no model is named so; left as it is"
    return apply(cmd, key), f"model {have!r} is the name of {key}: started on {key}"


def roster_pin(cmd: str, roster_cmd: str, roster_model, started_on=None):
    """(cmd, note): a bot's tab started again (a relaunch, a restore after a restart) on the model its roster entry pins
    now, as a wake does (`Api._agent_roster_config`): the entry's `model`, else the one in its own command, a display
    name taken as the key it stands for. Before this, only a wake read the roster: a tab started again came back on the
    model it had been woken with, whatever the bot's settings said since.
      - the tab runs another CLI than the entry (switched for its next wake), the entry pins no model, the model is not
        one the check knows for this command, the command is one `apply` cannot extend safely (`_rewritable`): unchanged
      - *started_on*: the model the tab's conversation started on, when the caller knows it better than the command
        does (pi: its session file's first model; a relaunch has put the model it was switched to since on the command,
        agent_pi.keep_model), as one name or the names it goes by (pi: its id and its `provider/id`: a bare-id pin on
        a provider models.json does not define has no `provider/id` row to compare with). The same as the roster's:
        unchanged, so that switch stays until the roster names another model. None: the model pinned on the command."""
    if not cmd or not _rewritable(cmd):
        return cmd, ""
    provider = provider_of(cmd)
    roster_cmd = roster_cmd or "claude"
    if not provider or provider != provider_of(roster_cmd):
        return cmd, ""
    want = ("" if roster_model is None else str(roster_model)).strip() or current_model(roster_cmd)
    if not want:
        return cmd, ""
    if not check(cmd, want)["ok"]:
        key = model_for_name(cmd, want)
        if not key:
            return cmd, f"the roster's model {want!r} is not one this command takes; left as it is"
        want = key
    if started_on is None:
        started_on = current_model(cmd)
    haves = [str(h).strip() for h in (started_on if isinstance(started_on, (list, tuple)) else [started_on]) if h]
    key = picker_key(cmd, want)
    if any(h == want or picker_key(cmd, h) == key for h in haves):
        return cmd, ""
    return apply(cmd, want), f"started on the roster's model {want} (was {haves[0] if haves else 'the CLI default'})"
