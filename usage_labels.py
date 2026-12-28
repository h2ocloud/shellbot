"""How an AI account reads on screen: plan names and the one-line account label.

Pure formatting for usage_probe and the accounts panel; no credentials, no I/O.
"""
from __future__ import annotations
import sf_lang

_ENTERPRISE_PLANS = {"team", "business", "enterprise", "edu"}
_PLAN_NICE = {
    "team": "Team", "business": "Business", "enterprise": "Enterprise",
    "edu": "Edu", "pro": "Pro", "plus": "Plus", "max": "Max", "free": "Free",
}


def plan_label(plan, org=None) -> str:
    """e.g. 'Team（企業·Acme）' / 'Pro（個人）'. '' if unknown."""
    if not plan:
        return ""
    low = plan.lower()
    nice = _PLAN_NICE.get(low, plan.capitalize())
    if low in _ENTERPRISE_PLANS:
        tag = sf_lang.pick(f"Enterprise·{org}", f"企業·{org}") if org else sf_lang.pick("Enterprise", "企業")
    else:
        tag = sf_lang.pick("Personal", "個人")
    return sf_lang.pick(f"{nice} ({tag})", f"{nice}（{tag}）")


def profile_account(profile: dict | None) -> str:
    """Format the safe account metadata stored by ShellFrame."""
    if not profile:
        return ""
    plan = plan_label(profile.get("plan"), profile.get("organization"))
    return " · ".join(
        p for p in (profile.get("email"), plan or profile.get("label")) if p
    )
