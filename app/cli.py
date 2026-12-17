"""Unified CLI and standalone launcher for Job Market Pulse."""

from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path
import sys

from dbio import ensure_initialized, get_backend


def _launch_streamlit(port: int, address: str) -> int:
    from streamlit.web import cli as stcli

    home_path = Path(__file__).resolve().parent / "Home.py"
    sys.argv = [
        "streamlit",
        "run",
        str(home_path),
        "--server.port",
        str(port),
        "--server.address",
        address,
        "--browser.gatherUsageStats",
        "false",
    ]
    return stcli.main() or 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="job-market-pulse",
        description="Job Market Pulse — Standalone Data Warehouse & Career Intelligence App",
    )
    parser.add_argument(
        "--backend",
        choices=["duckdb", "databricks"],
        help="Override warehouse backend for this run (default: auto-detect, DuckDB if unconfigured)",
    )
    parser.add_argument("--init-only", action="store_true", help="Initialize warehouse schema/marts and exit")
    parser.add_argument("--ingest", action="store_true", help="Run live ingestion + ELT pipeline before exiting/launching")
    parser.add_argument("--build-site", action="store_true", help="Export static GitHub Pages dashboard JSON to site/data")
    parser.add_argument("--export", metavar="PATH", help="Export application tracker Excel workbook to PATH")
    parser.add_argument("--no-ui", action="store_true", help="Do not launch the Streamlit web interface")
    parser.add_argument("--port", type=int, default=8501, help="Streamlit web server port (default: 8501)")
    parser.add_argument("--address", default="127.0.0.1", help="Streamlit bind address (default: 127.0.0.1)")

    args = parser.parse_args(argv)

    if args.backend:
        os.environ["DB_BACKEND"] = args.backend

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    backend = get_backend()
    print(f"[Job Market Pulse] Active warehouse backend: {backend}")
    ensure_initialized()

    if args.init_only:
        print("[Job Market Pulse] Warehouse schema and marts are ready.")
        return 0

    if args.ingest:
        from orchestration.run_pipeline import main as run_pipeline_main

        print("[Job Market Pulse] Running live ingestion & ELT pipeline...")
        run_pipeline_main()

    if args.export:
        from export.export_tracker import export_tracker_to_excel

        out_xlsx = export_tracker_to_excel(args.export)
        print(f"[Job Market Pulse] Exported tracker to {out_xlsx}")

    if args.build_site:
        from export.export_static_site import export_static_site

        out_json = export_static_site()
        print(f"[Job Market Pulse] Built static dashboard snapshot at {out_json}")

    if args.no_ui or (not args.ingest and (args.export or args.build_site)):
        return 0

    print(f"[Job Market Pulse] Launching web app at http://{args.address}:{args.port}")
    return _launch_streamlit(port=args.port, address=args.address)


if __name__ == "__main__":
    raise SystemExit(main())
