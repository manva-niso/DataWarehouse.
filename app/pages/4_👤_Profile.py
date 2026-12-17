"""Candidate Target Profile & Optional API Settings."""

import os
import sys
from pathlib import Path

# Ensure repository root is in sys.path
for _p in Path(__file__).resolve().parents:
    if (_p / "dbio").is_dir() and (_p / "app").is_dir():
        if str(_p) not in sys.path:
            sys.path.insert(0, str(_p))
        break

import streamlit as st

from app.crud import get_cataloged_skills, get_profile, upsert_profile
from dbio import ensure_initialized, get_backend, get_backend_notice, reset_backend_cache
from marts.refresh import refresh_mart_views

st.set_page_config(page_title="Target Profile - Job Market Pulse", page_icon="👤", layout="wide")
ensure_initialized()

st.title("👤 Target Career Profile & Settings")
st.caption("Customize your target roles, skills, and preferences to automatically adjust matching scores")

all_skills = get_cataloged_skills()
current = get_profile()

with st.form("profile_form"):
    st.subheader("1. Target Roles")
    all_roles = ["DE", "DA", "DS", "BI", "SWE", "OTHER"]
    default_roles = [r for r in current.get("target_roles", ["DE", "DA"]) if r in all_roles]
    selected_roles = st.multiselect("Target Role Families", all_roles, default=default_roles)

    st.subheader("2. Core Skills & Technologies")
    default_skills = [s for s in current.get("target_skills", ["SQL", "Python"]) if s in all_skills]
    selected_skills = st.multiselect("Key Skills to Match", all_skills, default=default_skills)

    c1, c2 = st.columns(2)
    with c1:
        st.subheader("3. Location Preferences")
        loc_str = st.text_input(
            "Preferred Locations (comma separated)",
            value=", ".join(current.get("preferred_locations", ["Remote", "India", "Bengaluru"])),
        )
        remote_options = ["ANY", "REMOTE_ONLY", "HYBRID", "ONSITE"]
        cur_remote = current.get("remote_preference", "ANY")
        remote_pref = st.selectbox(
            "Remote Preference",
            remote_options,
            index=remote_options.index(cur_remote) if cur_remote in remote_options else 0,
        )

    with c2:
        st.subheader("4. Seniority & Compensation")
        seniority_options = ["ENTRY", "MID", "SENIOR", "LEAD"]
        cur_sen = current.get("seniority_level", "ENTRY")
        seniority = st.selectbox(
            "Target Seniority Level",
            seniority_options,
            index=seniority_options.index(cur_sen) if cur_sen in seniority_options else 0,
        )
        sal_col1, sal_col2 = st.columns(2)
        with sal_col1:
            min_salary = st.number_input("Minimum Desired Salary", value=float(current.get("min_salary", 0.0)), step=50000.0)
        with sal_col2:
            currency_options = ["INR", "USD", "EUR", "GBP"]
            cur_curr = current.get("currency", "INR")
            currency = st.selectbox(
                "Currency",
                currency_options,
                index=currency_options.index(cur_curr) if cur_curr in currency_options else 0,
            )

    st.markdown("---")
    submitted = st.form_submit_button("💾 Save Profile & Re-score Matches", use_container_width=True)

    if submitted:
        locs = [l.strip() for l in loc_str.split(",") if l.strip()]
        try:
            upsert_profile(
                target_roles=selected_roles,
                target_skills=selected_skills,
                preferred_locations=locs,
                remote_preference=remote_pref,
                min_salary=min_salary,
                currency=currency,
                seniority_level=seniority,
            )
            refresh_mart_views()
            st.success("✅ Profile updated successfully! Your match scores have been recalculated.")
        except Exception as exc:
            st.error(f"Error saving profile: {exc}")

st.markdown("---")
with st.expander("⚙️ Optional External Integrations (Adzuna API & Databricks Override)"):
    backend = get_backend()
    st.write(f"**Active Warehouse Backend**: `{backend}`")
    notice = get_backend_notice()
    if notice:
        st.warning(f"⚠️ {notice}")
    st.caption(
        "Public ATS boards (Greenhouse, Lever, Ashby, Rippling) require zero API keys. "
        "To also ingest Adzuna search results or reconnect Databricks during this session, "
        "provide your credentials below (or update `.env` / Streamlit Secrets)."
    )
    with st.form("optional_keys_form"):
        adz_id = st.text_input("ADZUNA_APP_ID (optional)", value="", placeholder="your_adzuna_app_id")
        adz_key = st.text_input("ADZUNA_APP_KEY (optional)", value="", type="password", placeholder="your_adzuna_app_key")
        db_token = st.text_input("DATABRICKS_TOKEN (optional session override)", value="", type="password", placeholder="dapi_your_new_access_token")
        k1, k2, k3 = st.columns(3)
        with k1:
            adz_query = st.text_input("ADZUNA_QUERY", value=os.getenv("ADZUNA_QUERY", "data engineer"))
        with k2:
            adz_country = st.text_input("ADZUNA_COUNTRY", value=os.getenv("ADZUNA_COUNTRY", "in"))
        with k3:
            adz_pages = st.number_input("ADZUNA_PAGES", min_value=1, max_value=10, value=int(os.getenv("ADZUNA_PAGES", "1") or 1))
        apply_keys = st.form_submit_button("Apply Session Settings")
        if apply_keys:
            if adz_id.strip():
                os.environ["ADZUNA_APP_ID"] = adz_id.strip()
            if adz_key.strip():
                os.environ["ADZUNA_APP_KEY"] = adz_key.strip()
            if db_token.strip():
                os.environ["DATABRICKS_TOKEN"] = db_token.strip()
                os.environ.pop("DB_BACKEND", None)
                reset_backend_cache()
            os.environ["ADZUNA_QUERY"] = adz_query.strip() or "data engineer"
            os.environ["ADZUNA_COUNTRY"] = adz_country.strip() or "in"
            os.environ["ADZUNA_PAGES"] = str(int(adz_pages))
            st.success("Session settings applied! Run **🔄 Ingest Fresh Jobs** on the Browse page to pull with these settings.")
