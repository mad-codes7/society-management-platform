"""Report legacy occupancy discrepancies for one society without changing data."""

import argparse
import csv
import os
from pathlib import Path
import sys
from uuid import UUID

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError


REPORT = text("""
WITH scoped_residents AS (
    SELECT resident_id, unit_id, person_id, status
    FROM public.residents
    WHERE society_id = :society_id
),
active_residents AS (
    SELECT DISTINCT unit_id, person_id
    FROM scoped_residents
    WHERE status = 'ACTIVE'
),
unit_states AS (
    SELECT u.unit_id,
           CASE WHEN u.occupancy_status IN ('OCCUPIED', 'VACANT')
                THEN u.occupancy_status ELSE 'OTHER' END AS recorded_status,
           CASE WHEN EXISTS (SELECT 1 FROM active_residents r WHERE r.unit_id = u.unit_id)
                THEN 'OCCUPIED' ELSE 'VACANT' END AS expected_status,
           u.updated_at
    FROM public.units u
    WHERE u.society_id = :society_id
),
open_periods AS (
    SELECT occupancy_id, unit_id, person_id, move_in_date, move_out_date, updated_at,
           count(*) OVER (PARTITION BY unit_id, person_id) AS open_count
    FROM public.occupancy_history
    WHERE society_id = :society_id AND status = 'ACTIVE'
),
discrepancies AS (
    SELECT 'UNIT_STATUS_MISMATCH' AS discrepancy_type, u.unit_id, NULL::uuid AS person_id,
           u.unit_id AS record_id, NULL::uuid AS resident_id,
           NULL::date AS move_in_date, NULL::date AS move_out_date,
           u.updated_at AS record_updated_at, u.recorded_status, u.expected_status
    FROM unit_states u
    WHERE (u.recorded_status = 'OCCUPIED') <> (u.expected_status = 'OCCUPIED')

    UNION ALL
    SELECT 'OPEN_OCCUPANCY_WITHOUT_RESIDENT', o.unit_id, o.person_id, o.occupancy_id, NULL,
           o.move_in_date, o.move_out_date, o.updated_at, NULL, NULL
    FROM open_periods o
    WHERE NOT EXISTS (
        SELECT 1 FROM scoped_residents r WHERE r.unit_id = o.unit_id AND r.person_id = o.person_id
    )

    UNION ALL
    SELECT 'MULTIPLE_OPEN_OCCUPANCIES', o.unit_id, o.person_id, o.occupancy_id, NULL,
           o.move_in_date, o.move_out_date, o.updated_at, NULL, NULL
    FROM open_periods o
    WHERE o.open_count > 1

    UNION ALL
    SELECT 'VEHICLE_WITH_INACTIVE_RESIDENT', v.unit_id, v.person_id, v.vehicle_id, r.resident_id,
           NULL, NULL, v.updated_at, NULL, NULL
    FROM public.vehicles v
    JOIN scoped_residents r ON r.unit_id = v.unit_id AND r.person_id = v.person_id
    WHERE v.society_id = :society_id AND r.status = 'INACTIVE'
      AND NOT EXISTS (
          SELECT 1 FROM active_residents a WHERE a.unit_id = v.unit_id AND a.person_id = v.person_id
      )
)
SELECT CAST(:society_id AS uuid) AS society_id, discrepancies.*
FROM discrepancies
ORDER BY discrepancy_type, unit_id, person_id, move_in_date, record_id, resident_id
""")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--society-id", type=UUID, required=True, help="UUID of the society to inspect")
    parser.add_argument("--csv", type=Path, help="Write CSV to a new file instead of the console")
    args = parser.parse_args()

    database_url = os.environ.get("OCCUPANCY_REPORT_DATABASE_URL")
    if not database_url:
        parser.error("Set OCCUPANCY_REPORT_DATABASE_URL to an authorized read-only PostgreSQL connection.")
    try:
        url = make_url(database_url)
        if url.drivername not in {"postgresql", "postgresql+psycopg"}:
            parser.error("Use a PostgreSQL URL with the psycopg driver.")
        engine = create_engine(url.set(drivername="postgresql+psycopg"), hide_parameters=True)
        try:
            with engine.begin() as connection:
                connection.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
                params = {"society_id": args.society_id}
                found = connection.scalar(text(
                    "SELECT EXISTS (SELECT 1 FROM public.societies WHERE society_id = :society_id)"
                ), params)
                if not found:
                    parser.exit(2, "The society was not found or is not visible to the reviewer.\n")
                result = connection.execute(REPORT, params)
                columns, rows = list(result.keys()), result.all()
        finally:
            engine.dispose()
    except (SQLAlchemyError, ValueError):
        parser.exit(2, "Report query failed. Check the connection, schema, and reviewer access.\n")

    try:
        if args.csv:
            with args.csv.open("x", encoding="utf-8", newline="") as output:
                writer = csv.writer(output)
                writer.writerow(columns)
                writer.writerows(rows)
        else:
            writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
            writer.writerow(columns)
            writer.writerows(rows)
    except OSError:
        parser.exit(2, "Could not write the report. CSV output requires a new, writable file.\n")
    print(f"{len(rows)} discrepancy row(s) for {args.society_id}.", file=sys.stderr)


if __name__ == "__main__":
    main()
