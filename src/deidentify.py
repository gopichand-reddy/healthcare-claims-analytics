"""Remove direct identifiers before data leaves the secure environment.

The approach follows ideas from the HIPAA Safe Harbor method: drop names, replace IDs, keep
only the first three ZIP digits, and cap ages at 90. Service dates are shifted by a
member-specific offset that preserves the gaps between events. This is a demonstration, not a
compliance determination; Safe Harbor itself allows only the year of a date to be kept.
"""
import hashlib
import hmac
import os
import secrets

import pandas as pd

MAX_SHIFT_DAYS = 182


def get_key():
    """Read the secret from the environment, or make a one-off key for this run."""
    value = os.environ.get("DEID_KEY")
    return value.encode() if value else secrets.token_bytes(32)


def _digest(key, purpose, value):
    return hmac.new(key, f"{purpose}:{value}".encode(), hashlib.sha256).digest()


def pseudonym(key, value):
    return _digest(key, "id", value).hex()[:16]


def shift_days(key, value):
    """A stable offset between -182 and 182 days, never zero."""
    offset = int.from_bytes(_digest(key, "date", value)[:4], "big") % (2 * MAX_SHIFT_DAYS)
    return offset - MAX_SHIFT_DAYS if offset < MAX_SHIFT_DAYS else offset - MAX_SHIFT_DAYS + 1


def deidentify_members(members, key, as_of):
    age = (pd.Timestamp(as_of) - members["birth_date"]).dt.days // 365.25
    return pd.DataFrame({
        "person_key": [pseudonym(key, m) for m in members["member_id"]],
        "age": age.clip(upper=90).astype(int),
        "sex": members["sex"].to_numpy(),
        "zip3": members["zip_code"].str[:3].to_numpy(),
        "region": members["region"].to_numpy(),
        "has_diabetes": members["has_diabetes"].to_numpy(),
    })


def deidentify_events(events, key, date_columns, drop=()):
    """Swap member_id for a pseudonym and shift every date by the member's offset."""
    out = events.drop(columns=["member_id", *drop])
    out.insert(0, "person_key", [pseudonym(key, m) for m in events["member_id"]])
    shift = pd.to_timedelta([shift_days(key, m) for m in events["member_id"]], unit="D")
    for column in date_columns:
        out[column] = events[column] + shift
    return out


def suppress_small_cells(frame, count_column, value_columns, minimum=11):
    """Blank out results based on fewer than `minimum` people."""
    out = frame.copy()
    small = out[count_column] < minimum
    out[[count_column, *value_columns]] = out[[count_column, *value_columns]].astype(float)
    out.loc[small, [count_column, *value_columns]] = float("nan")
    return out
