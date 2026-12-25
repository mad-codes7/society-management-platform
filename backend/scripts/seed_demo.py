"""Populate a disposable, explicitly marked local frontend demo database."""

import argparse
from datetime import date
from getpass import getpass
import os
from pathlib import Path
from uuid import UUID, uuid5

from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, exists, select, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import (
    Building, EmergencyContact, FamilyMember, Floor, Gate, GuardAssignment, Lease, OccupancyHistory,
    Ownership, Person, Resident, Society, SocietyMembership, Unit, UnitType,
    User, UserRole, Vehicle,
)


DEMO_DATABASE = "society_management_demo"
DEMO_MARKER = "SMP local synthetic demo only"
SOCIETIES = (
    (UUID("04100000-0000-4000-8000-000000000001"), "amber", "Amber Lantern Demo Society", "01"),
    (UUID("04100000-0000-4000-8000-000000000002"), "indigo", "Indigo Kite Demo Society", "02"),
)
LEASE_START = date(2025, 7, 1)
HISTORY_START = date(2025, 1, 1)
HISTORY_END = date(2025, 6, 30)


class DemoSeedError(Exception):
    """An operator-correctable seed precondition."""


def demo_url(database_url: str) -> URL:
    try:
        url = make_url(database_url)
    except ArgumentError:
        raise DemoSeedError("Invalid DATABASE_URL.") from None
    if (
        url.drivername not in {"postgresql", "postgresql+psycopg"}
        or url.host != "127.0.0.1"
        or url.port is None
        or not url.username
        or not url.password
        or url.database != DEMO_DATABASE
        or url.query
    ):
        raise DemoSeedError(
            "Use a password-authenticated PostgreSQL URL for 127.0.0.1 with an explicit port, "
            f"database {DEMO_DATABASE}, and no URL options."
        )
    return url.set(drivername="postgresql+psycopg")


def guard_database(db: Session) -> bool:
    # Docker can translate the loopback client connection to a container address.
    database, marker = db.execute(text("""
        SELECT current_database(), pg_catalog.shobj_description(oid, 'pg_database')
        FROM pg_catalog.pg_database WHERE datname = current_database()
    """)).one()
    if (database, marker) != (DEMO_DATABASE, DEMO_MARKER):
        raise DemoSeedError("The database is not explicitly marked as the local synthetic demo target.")

    db.execute(text("SET LOCAL search_path TO public"))
    # Serialize seed attempts through the first successful commit.
    db.execute(text("SELECT pg_advisory_xact_lock(401040401)"))
    head = ScriptDirectory(str(Path(__file__).resolve().parents[1] / "alembic")).get_current_head()
    if db.scalars(text("SELECT version_num FROM alembic_version")).all() != [head]:
        raise DemoSeedError("Apply the current Alembic head to the demo database first.")

    seeded_ids = set(db.scalars(select(Society.society_id).where(
        Society.society_id.in_([society[0] for society in SOCIETIES])
    )))
    if len(seeded_ids) == len(SOCIETIES):
        return False
    if any(db.scalar(select(exists().select_from(model))) for model in (Society, User, Person)):
        raise DemoSeedError("Initial seeding requires an empty demo database for societies, users and persons.")
    return True


def create_account(db: Session, login: str, name: str, password: str, *, platform_admin: bool = False) -> User:
    from app.core.security import hash_password

    email = f"{login}@example.com"
    account = User(
        email=email, person=Person(full_name=name, email=email),
        password_hash=hash_password(password), is_active=True, is_super_admin=platform_admin,
    )
    db.add(account)
    db.flush()
    return account


def assign_membership(db: Session, user: User, society: Society, role_id: UUID) -> None:
    membership = SocietyMembership(user_id=user.user_id, society_id=society.society_id, status="ACTIVE")
    db.add(membership)
    db.flush()
    db.add(UserRole(membership_id=membership.membership_id, role_id=role_id))


def seed_society(db: Session, spec: tuple, roles: dict, dual: User, password: str) -> None:
    society_id, slug, name, suffix = spec
    society = Society(society_id=society_id, name=name, registration_no=f"DEMO-{suffix}")
    db.add(society)
    db.flush()
    building = Building(society_id=society_id, name="Demo Block", code="BLOCK-A", total_floors=2)
    unit_type = UnitType(society_id=society_id, name="Demo 2 bedroom", area_unit="sqft", default_area=850)
    db.add_all([building, unit_type])
    db.flush()
    first = Floor(building_id=building.building_id, floor_number=1)
    second = Floor(building_id=building.building_id, floor_number=2)
    db.add_all([first, second])
    db.flush()
    home, rental, _ = units = [
        Unit(
            society_id=society_id, building_id=building.building_id, floor_id=floor.floor_id,
            unit_type_id=unit_type.unit_type_id, unit_number=number, occupancy_status=status,
        )
        for floor, number, status in (
            (first, "101", "OCCUPIED"), (first, "102", "OCCUPIED"), (second, "201", "VACANT")
        )
    ]
    db.add_all(units)
    db.flush()
    accounts = {}
    for label, role in (
        ("admin", "Society Admin"), ("owner", "Owner/Resident"),
        ("tenant", "Tenant"), ("guard", "Security Guard"),
    ):
        account = create_account(db, f"demo.{slug}.{label}", f"Demo {slug.title()} {label.title()}", password)
        accounts[label] = account
        assign_membership(db, account, society, roles[role].role_id)
    dual_role = "Society Admin" if slug == "amber" else "Security Guard"
    assign_membership(db, dual, society, roles[dual_role].role_id)

    owner_id, tenant_id = accounts["owner"].person_id, accounts["tenant"].person_id
    family = Person(full_name=f"Demo {slug.title()} Household Member")
    db.add(family)
    db.flush()
    owner = Resident(
        society_id=society_id, unit_id=home.unit_id, person_id=owner_id,
        resident_type="OWNER", is_primary=True,
    )
    db.add_all([
        owner,
        Resident(society_id=society_id, unit_id=rental.unit_id, person_id=tenant_id, resident_type="TENANT", is_primary=True),
        Resident(society_id=society_id, unit_id=home.unit_id, person_id=family.person_id, resident_type="FAMILY"),
    ])
    db.flush()

    db.add_all([
        FamilyMember(
            society_id=society_id, resident_id=owner.resident_id, person_id=family.person_id,
            relationship="SIBLING", emergency_contact=False, app_access_enabled=False,
        ),
        EmergencyContact(
            society_id=society_id, resident_id=owner.resident_id,
            name=f"Demo {slug.title()} Contact", relationship="FRIEND", mobile=f"+120255501{suffix}", priority=1,
        ),
        Vehicle(
            society_id=society_id, unit_id=home.unit_id, person_id=owner_id,
            registration_number=f"DEMO-{suffix}-OWNER", vehicle_type="CAR", colour="Blue",
        ),
        Vehicle(
            society_id=society_id, unit_id=rental.unit_id, person_id=tenant_id,
            registration_number=f"DEMO-{suffix}-TENANT", vehicle_type="CAR", colour="Silver",
        ),
    ])
    for unit in (home, rental):
        db.add(Ownership(
            society_id=society_id, unit_id=unit.unit_id, person_id=owner_id,
            share_percentage=100, start_date=HISTORY_START,
        ))
    for person_id, unit, kind, start in (
        (owner_id, home, "OWNER", HISTORY_START),
        (family.person_id, home, "FAMILY", HISTORY_START),
        (tenant_id, rental, "TENANT", LEASE_START),
    ):
        db.add(OccupancyHistory(
            society_id=society_id, unit_id=unit.unit_id, person_id=person_id,
            occupancy_type=kind, move_in_date=start,
        ))
    db.add(OccupancyHistory(
        society_id=society_id, unit_id=rental.unit_id, person_id=tenant_id, occupancy_type="TENANT",
        move_in_date=HISTORY_START, move_out_date=HISTORY_END, status="INACTIVE",
    ))
    for start, end, status in ((HISTORY_START, HISTORY_END, "INACTIVE"), (LEASE_START, None, "ACTIVE")):
        db.add(Lease(
            society_id=society_id, unit_id=rental.unit_id, owner_person_id=owner_id,
            tenant_person_id=tenant_id, lease_start=start, lease_end=end, status=status,
        ))


def seed_demo_gates(db: Session) -> None:
    for society_id, slug, _, _ in SOCIETIES:
        for gate_name, login in (
            ("Demo Main Gate", f"demo.{slug}.guard"),
            ("Demo Service Gate", "demo.dual" if slug == "indigo" else None),
        ):
            gate_id = uuid5(society_id, gate_name)
            if db.get(Gate, gate_id) is None:
                db.add(Gate(gate_id=gate_id, society_id=society_id, name=gate_name))
                db.flush()
            if login is None:
                continue
            assignment_id = uuid5(gate_id, login)
            if db.get(GuardAssignment, assignment_id) is not None:
                continue
            membership = db.scalar(select(SocietyMembership).join(User).where(
                SocietyMembership.society_id == society_id, User.email == f"{login}@example.com",
            ))
            if membership is None:
                raise DemoSeedError("The existing synthetic guard membership could not be found.")
            db.add(GuardAssignment(
                assignment_id=assignment_id, society_id=society_id, gate_id=gate_id,
                membership_id=membership.membership_id, starts_at=membership.joined_at,
            ))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--development-only", action="store_true", required=True)
    parser.parse_args()

    from app.core.config import settings
    from app.core.security import MIN_PASSWORD_LENGTH
    from scripts.seed_rbac import seed_permissions, seed_role_permissions, seed_roles

    try:
        url = demo_url(settings.database_url)
        engine = create_engine(url, connect_args={"hostaddr": "127.0.0.1"}, hide_parameters=True)
        try:
            with Session(engine) as db, db.begin():
                initialize = guard_database(db)
                roles = seed_roles(db)
                seed_role_permissions(db, roles, seed_permissions(db))
                if initialize:
                    password = os.environ.get("DEMO_SEED_PASSWORD") or getpass("New local demo password: ")
                    if not MIN_PASSWORD_LENGTH <= len(password) <= 1024:
                        raise DemoSeedError(f"Use a demo password between {MIN_PASSWORD_LENGTH} and 1024 characters.")
                    create_account(db, "demo.superadmin", "Demo Platform Administrator", password, platform_admin=True)
                    dual = create_account(db, "demo.dual", "Demo Two-Society User", password)
                    for spec in SOCIETIES:
                        seed_society(db, spec, roles, dual, password)
                seed_demo_gates(db)
        finally:
            engine.dispose()
    except DemoSeedError as error:
        parser.exit(2, f"Demo seed refused: {error}\n")
    except SQLAlchemyError:
        parser.exit(2, "Demo seed failed. Check the local connection, migrations and database permissions.\n")
    print("Amber and Indigo demo records are ready. Existing accounts and passwords were preserved.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
