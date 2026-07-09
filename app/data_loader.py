"""Loads user base from Metabase and decrypts SSNs locally."""

import io
import os
import logging
import requests
import pandas as pd
from app.crypto import decrypt_string

logger = logging.getLogger(__name__)

# --- Metabase config ---
METABASE_HOST = os.environ["METABASE_HOST"]
METABASE_USERNAME = os.environ["METABASE_USERNAME"]
METABASE_PASSWORD = os.environ["METABASE_PASSWORD"]
METABASE_CARD_ID = 8269

# Cache path
CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
CACHE_FILE = os.path.join(CACHE_DIR, "user_base_cache.csv")


def _get_metabase_session() -> str:
    resp = requests.post(
        f"{METABASE_HOST}/api/session",
        json={"username": METABASE_USERNAME, "password": METABASE_PASSWORD},
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()["id"]


def _fetch_metabase_users(session_token: str) -> pd.DataFrame:
    """Fetch all Continental users from Metabase card 8269 via CSV export.

    Uses the /query/csv endpoint to bypass the default 2,000 row limit.
    """
    resp = requests.post(
        f"{METABASE_HOST}/api/card/{METABASE_CARD_ID}/query/csv",
        headers={"X-Metabase-Session": session_token},
        timeout=600,
    )
    resp.raise_for_status()
    df = pd.read_csv(io.StringIO(resp.text))
    logger.info(f"Fetched {len(df)} rows from Metabase card {METABASE_CARD_ID}")
    return df


def load_user_base(force_refresh: bool = False) -> pd.DataFrame:
    """
    Returns DataFrame with columns:
        bright_uid, first_name, last_name, date_of_birth, ssn, email, phone,
        street_address, city, state, zip_code
    """
    if not force_refresh and os.path.exists(CACHE_FILE):
        return pd.read_csv(CACHE_FILE)

    # Step 1: Fetch user base from Metabase (includes encrypted SSN)
    logger.info("Fetching user base from Metabase...")
    session_token = _get_metabase_session()
    df = _fetch_metabase_users(session_token)

    # Step 2: Decrypt SSNs locally
    logger.info(f"Decrypting SSNs for {len(df)} users (this may take ~3 minutes)...")
    if "ssn" in df.columns:
        df["ssn"] = df["ssn"].apply(decrypt_string)
    logger.info("SSN decryption complete.")

    # Ensure expected columns exist
    for col in ["bright_uid", "first_name", "last_name", "date_of_birth",
                "ssn", "email", "phone", "street_address", "city", "state", "zip_code"]:
        if col not in df.columns:
            df[col] = None

    # Deduplicate by bright_uid
    df = df.drop_duplicates(subset="bright_uid", keep="first")

    # Cache locally
    os.makedirs(CACHE_DIR, exist_ok=True)
    df.to_csv(CACHE_FILE, index=False)

    return df


def get_cache_info() -> dict:
    if os.path.exists(CACHE_FILE):
        import datetime
        mtime = os.path.getmtime(CACHE_FILE)
        dt = datetime.datetime.fromtimestamp(mtime, tz=datetime.timezone.utc)
        # Read only the ssn column to count, avoid loading full file
        ssn_col = pd.read_csv(CACHE_FILE, usecols=["ssn"])
        total = len(ssn_col)
        with_ssn = int(ssn_col["ssn"].notna().sum())
        return {
            "cached": True,
            "last_refreshed": dt.isoformat(),
            "total_users": total,
            "users_with_ssn": with_ssn,
        }
    return {"cached": False}
