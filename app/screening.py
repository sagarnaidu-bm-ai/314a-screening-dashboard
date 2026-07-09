"""314a screening matching logic — Tier 1 (exact) and Tier 2 (partial)."""

from __future__ import annotations

import re
from datetime import datetime
import pandas as pd


def _normalize(val) -> str:
    if val is None or pd.isna(val):
        return ""
    return str(val).strip().lower()


def _normalize_ssn(val) -> str:
    if val is None or pd.isna(val):
        return ""
    return re.sub(r"[^0-9]", "", str(val))


def _normalize_phone(val) -> str:
    if val is None or pd.isna(val):
        return ""
    digits = re.sub(r"[^0-9]", "", str(val))
    # Take last 10 digits (strip country code)
    if len(digits) > 10:
        digits = digits[-10:]
    return digits


def _normalize_dob(val) -> str:
    """Normalize DOB to YYYY-MM-DD for comparison."""
    if val is None or pd.isna(val):
        return ""
    s = str(val).strip()
    # Try common formats
    for fmt in [
        "%Y-%m-%d",
        "%m/%d/%Y",
        "%m-%d-%Y",
        "%d/%m/%Y",
        "%B %d, %Y",      # "October 28, 1990"
        "%b %d, %Y",      # "Oct 28, 1990"
        "%m/%d/%y",
        "%Y%m%d",
    ]:
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    # Fallback: return lowered/trimmed
    return s.lower().strip()


def _normalize_street(val) -> str:
    if val is None or pd.isna(val):
        return ""
    s = str(val).strip().lower()
    # Basic street normalization
    replacements = {
        " street": " st",
        " avenue": " ave",
        " drive": " dr",
        " road": " rd",
        " boulevard": " blvd",
        " lane": " ln",
        " court": " ct",
        " place": " pl",
        " circle": " cir",
        " apartment": " apt",
        " suite": " ste",
        " unit ": " unit ",
    }
    for old, new in replacements.items():
        s = s.replace(old, new)
    # Remove # and extra spaces
    s = re.sub(r"[#.,]", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _to_str(val) -> str:
    """Convert any value to a plain Python string, handling NaN/None."""
    if val is None or (hasattr(val, '__class__') and val != val):
        return ""
    return str(val)


def _normalize_zip(val) -> str:
    if val is None or pd.isna(val):
        return ""
    s = re.sub(r"[^0-9]", "", str(val))
    return s[:5] if len(s) >= 5 else s


def screen_subjects(subjects_df: pd.DataFrame, users_df: pd.DataFrame) -> list[dict]:
    """
    Screen 314a subjects against user base.
    Returns list of match dicts with tier and match type info.
    """
    # Pre-normalize user data for faster matching
    users = users_df.copy()
    users["_fn"] = users["first_name"].apply(_normalize)
    users["_ln"] = users["last_name"].apply(_normalize)
    users["_dob"] = users["date_of_birth"].apply(_normalize_dob)
    users["_ssn"] = users["ssn"].apply(_normalize_ssn)
    users["_phone"] = users["phone"].apply(_normalize_phone)
    users["_email"] = users["email"].apply(_normalize)
    users["_street"] = users.get("street_address", pd.Series(dtype=str)).apply(_normalize_street)
    users["_zip"] = users["zip_code"].apply(_normalize_zip)

    # Build lookup indexes for fast matching
    ssn_index = {}  # ssn -> list of user row indices
    for idx, ssn in users["_ssn"].items():
        if ssn:
            ssn_index.setdefault(ssn, []).append(idx)

    name_dob_index = {}  # (ln, fn, dob) -> list of indices
    for idx, row in users[["_ln", "_fn", "_dob"]].iterrows():
        key = (row["_ln"], row["_fn"], row["_dob"])
        if key[0] and key[2]:  # at least last name and dob
            name_dob_index.setdefault(key, []).append(idx)

    ln_dob_index = {}  # (ln, dob) -> list of indices
    for idx, row in users[["_ln", "_dob"]].iterrows():
        key = (row["_ln"], row["_dob"])
        if key[0] and key[1]:
            ln_dob_index.setdefault(key, []).append(idx)

    phone_index = {}
    for idx, phone in users["_phone"].items():
        if phone:
            phone_index.setdefault(phone, []).append(idx)

    email_index = {}
    for idx, email in users["_email"].items():
        if email:
            email_index.setdefault(email, []).append(idx)

    name_zip_index = {}  # (ln, fn, zip) -> list of indices
    for idx, row in users[["_ln", "_fn", "_zip"]].iterrows():
        key = (row["_ln"], row["_fn"], row["_zip"])
        if key[0] and key[1] and key[2]:
            name_zip_index.setdefault(key, []).append(idx)

    name_addr_index = {}  # (ln, fn, street, zip) -> list of indices
    for idx, row in users[["_ln", "_fn", "_street", "_zip"]].iterrows():
        key = (row["_ln"], row["_fn"], row["_street"], row["_zip"])
        if key[0] and key[1] and key[2] and key[3]:
            name_addr_index.setdefault(key, []).append(idx)

    # Transposed name + dob index: (ln=fn, fn=ln, dob)
    transposed_index = {}
    for idx, row in users[["_ln", "_fn", "_dob"]].iterrows():
        key = (row["_fn"], row["_ln"], row["_dob"])  # swapped
        if key[0] and key[1] and key[2]:
            transposed_index.setdefault(key, []).append(idx)

    matches = []
    seen_pairs = set()  # (subject_id, bright_uid) to avoid duplicates

    for _, subj in subjects_df.iterrows():
        subj_id = subj.get("id", subj.name)
        s_fn = _normalize(subj.get("first_name"))
        s_ln = _normalize(subj.get("last_name"))
        s_dob = _normalize_dob(subj.get("dob"))
        s_ssn = _normalize_ssn(subj.get("number")) if _normalize(subj.get("number_type")) in ("ssn", "tin", "ssn/tin") else ""
        s_phone = _normalize_phone(subj.get("phone"))
        s_email = _normalize(subj.get("electronic_address"))
        s_street = _normalize_street(subj.get("street"))
        s_zip = _normalize_zip(subj.get("zip"))

        # Also check alias names
        s_alias_fn = _normalize(subj.get("alias_first_name"))
        s_alias_ln = _normalize(subj.get("alias_last_name"))

        s_tracking = _to_str(subj.get("tracking_number"))

        def _add_match(user_idx, tier, match_type, details=""):
            # Deduplicate by (tracking_number, subject_name, bright_uid) so the same
            # 314a person with multiple address variants doesn't produce duplicate matches
            pair = (s_tracking, s_ln, s_fn, s_dob, users.at[user_idx, "bright_uid"])
            if pair in seen_pairs:
                return
            seen_pairs.add(pair)
            u = users.loc[user_idx]
            matches.append({
                "subject_id": int(subj_id) if subj_id == subj_id else 0,
                "tracking_number": _to_str(subj.get("tracking_number")),
                "subject_first_name": _to_str(subj.get("first_name")),
                "subject_last_name": _to_str(subj.get("last_name")),
                "subject_dob": _to_str(subj.get("dob")),
                "subject_number": _to_str(subj.get("number")),
                "subject_number_type": _to_str(subj.get("number_type")),
                "batch_id": int(subj.get("batch_id")) if subj.get("batch_id") == subj.get("batch_id") else None,
                "batch_filename": _to_str(subj.get("batch_filename")),
                "bright_uid": _to_str(u["bright_uid"]),
                "user_first_name": _to_str(u.get("first_name")),
                "user_last_name": _to_str(u.get("last_name")),
                "user_dob": _to_str(u.get("date_of_birth")),
                "user_ssn_last4": str(u.get("ssn", ""))[-4:] if u.get("ssn") and _to_str(u.get("ssn")) else "",
                "user_email": _to_str(u.get("email")),
                "user_phone": _to_str(u.get("phone")),
                "match_tier": tier,
                "match_type": match_type,
                "match_details": details,
            })

        # --- TIER 1: Exact Matches ---

        # 1a. SSN/TIN exact match
        if s_ssn and s_ssn in ssn_index:
            for idx in ssn_index[s_ssn]:
                _add_match(idx, "Tier 1", "SSN/TIN", f"SSN match: ***{s_ssn[-4:]}")

        # 1b. Full Name + DOB
        if s_ln and s_fn and s_dob:
            key = (s_ln, s_fn, s_dob)
            for idx in name_dob_index.get(key, []):
                _add_match(idx, "Tier 1", "Full Name + DOB",
                           f"{s_fn} {s_ln} / {s_dob}")
            # Also check alias
            if s_alias_ln and s_alias_fn:
                alias_key = (_normalize(s_alias_ln), _normalize(s_alias_fn), s_dob)
                for idx in name_dob_index.get(alias_key, []):
                    _add_match(idx, "Tier 1", "Full Name + DOB (alias)",
                               f"Alias: {s_alias_fn} {s_alias_ln} / {s_dob}")

        # 1c. Full Name + Address
        if s_ln and s_fn and s_street and s_zip:
            key = (s_ln, s_fn, s_street, s_zip)
            for idx in name_addr_index.get(key, []):
                _add_match(idx, "Tier 1", "Full Name + Address",
                           f"{s_fn} {s_ln} / {s_street}, {s_zip}")

        # --- TIER 2: Partial Matches ---

        # 2a. Last Name + DOB only (first name missing or different)
        if s_ln and s_dob:
            key = (s_ln, s_dob)
            for idx in ln_dob_index.get(key, []):
                u_fn = users.at[idx, "_fn"]
                if u_fn != s_fn:  # Only if first name doesn't match (otherwise it's Tier 1)
                    _add_match(idx, "Tier 2", "Last Name + DOB",
                               f"LN={s_ln}, DOB={s_dob}, subject FN={s_fn}, user FN={u_fn}")

        # 2b. Name + ZIP (no full address)
        if s_ln and s_fn and s_zip:
            key = (s_ln, s_fn, s_zip)
            for idx in name_zip_index.get(key, []):
                _add_match(idx, "Tier 2", "Name + ZIP",
                           f"{s_fn} {s_ln} / ZIP={s_zip}")

        # 2c. Phone exact match
        if s_phone and s_phone in phone_index:
            for idx in phone_index[s_phone]:
                _add_match(idx, "Tier 2", "Phone",
                           f"Phone match: {s_phone}")

        # 2d. Email exact match
        if s_email and s_email in email_index:
            for idx in email_index[s_email]:
                _add_match(idx, "Tier 2", "Email",
                           f"Email match: {s_email}")

        # 2e. Name transposition + DOB
        if s_ln and s_fn and s_dob and s_ln != s_fn:
            key = (s_ln, s_fn, s_dob)  # In transposed index, user's fn/ln are swapped
            for idx in transposed_index.get(key, []):
                _add_match(idx, "Tier 2", "Name Transposition + DOB",
                           f"Swapped: subject={s_fn} {s_ln}, user={users.at[idx, '_fn']} {users.at[idx, '_ln']}")

    return matches
