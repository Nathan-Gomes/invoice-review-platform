"""
services/settings_service.py
"""

from decimal import Decimal, InvalidOperation

from engine import db, extraction, reporting
from backend.schemas.overview import ThresholdSettings, DismissedPatternOut
from backend.schemas.properties import OccupancyImportRow

_MAX_SQLITE_INTEGER = 2**63 - 1


def get_thresholds() -> ThresholdSettings:
    conn = db.get_conn()
    try:
        s = db.get_all_settings(conn)
        return ThresholdSettings(
            threshold_yoy_pct=float(s.get("threshold_yoy_pct", 15)),
            threshold_usage_pct=float(s.get("threshold_usage_pct", 20)),
            threshold_rate_pct=float(s.get("threshold_rate_pct", 10)),
            threshold_sustained_months=int(s.get("threshold_sustained_months", 2)),
            threshold_stddev=float(s.get("threshold_stddev", 2)),
        )
    finally:
        conn.close()


def update_thresholds(payload: ThresholdSettings) -> ThresholdSettings:
    conn = db.get_conn()
    try:
        db.set_setting(conn, "threshold_yoy_pct", payload.threshold_yoy_pct)
        db.set_setting(conn, "threshold_usage_pct", payload.threshold_usage_pct)
        db.set_setting(conn, "threshold_rate_pct", payload.threshold_rate_pct)
        db.set_setting(conn, "threshold_sustained_months", payload.threshold_sustained_months)
        db.set_setting(conn, "threshold_stddev", payload.threshold_stddev)
        return payload
    finally:
        conn.close()


def list_dismissed_patterns() -> list[DismissedPatternOut]:
    conn = db.get_conn()
    try:
        return [DismissedPatternOut(**dict(p)) for p in db.list_dismissed_patterns(conn)]
    finally:
        conn.close()


def _parse_unit_count(value: str) -> int | None:
    try:
        count = Decimal(value)
    except InvalidOperation:
        return None
    if not count.is_finite() or not 0 <= count <= _MAX_SQLITE_INTEGER:
        return None
    if count != count.to_integral_value():
        return None
    return int(count)


def _occupancy_import_rows(conn, file_bytes: bytes, filename: str):
    # Preserve numeric text until validation so CSV counts cannot be rounded by type inference.
    df = extraction.read_tabular_file(file_bytes, filename, dtype=str)
    df.columns = [c.strip().lower() for c in df.columns]
    properties = db.list_properties(conn)
    for _, row in df.iterrows():
        property_name = str(row.get("property", ""))
        prop_match = next(
            (p for p in properties if p["name"].lower() == property_name.lower()), None
        )
        occupied = _parse_unit_count(str(row.get("occupied_units", "")))
        vacant = _parse_unit_count(str(row.get("vacant_units", "")))
        reason = None
        if not prop_match:
            reason = "Property name not found"
        elif occupied is None:
            reason = "occupied_units must be a non-negative whole number"
        elif vacant is None:
            reason = "vacant_units must be a non-negative whole number"
        elif prop_match["units"] and occupied + vacant > prop_match["units"]:
            reason = f"Occupied+vacant exceeds total units ({prop_match['units']})"

        yield prop_match["id"] if prop_match else None, OccupancyImportRow(
            property_name=property_name,
            month=str(row.get("month", "")),
            occupied_units=occupied or 0,
            vacant_units=vacant or 0,
            valid=reason is None,
            reason=reason,
        )


def preview_occupancy_import(file_bytes: bytes, filename: str) -> list[OccupancyImportRow]:
    conn = db.get_conn()
    try:
        return [row for _, row in _occupancy_import_rows(conn, file_bytes, filename)]
    finally:
        conn.close()


def commit_occupancy_import(file_bytes: bytes, filename: str) -> dict:
    conn = db.get_conn()
    try:
        imported, skipped = 0, 0
        for property_id, row in _occupancy_import_rows(conn, file_bytes, filename):
            if not row.valid:
                skipped += 1
                continue
            db.upsert_occupancy(conn, property_id, row.month, row.occupied_units, row.vacant_units)
            imported += 1
        return {"imported": imported, "skipped": skipped}
    finally:
        conn.close()


def create_backup() -> str:
    dest = db.DATA_DIR / f"backup_{db.now_iso().replace(':', '-')}.db"
    db.backup_db(str(dest))
    return str(dest)


def export_csv_zip() -> bytes:
    return db.export_all_csv_zip()


def generate_report(fmt: str, month: str | None) -> tuple[bytes, str, str]:
    conn = db.get_conn()
    try:
        findings = db.list_findings(conn)
        if fmt == "md":
            content = reporting.generate_markdown(findings, month=month)
            return content.encode(), "text/markdown", "monthly_action_report.md"
        if fmt == "csv":
            content = reporting.generate_csv(findings, month=month)
            return content.encode(), "text/csv", "monthly_action_report.csv"
        if fmt == "pdf":
            content = reporting.generate_pdf(findings, month=month)
            return content, "application/pdf", "monthly_action_report.pdf"
        raise ValueError(f"Unknown format: {fmt}")
    finally:
        conn.close()
