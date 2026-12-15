"""Atomic SQLite Booking Engine for Mercer & Vine Hospitality.

Guarantees 0% double-bookings via SQLite WAL mode + explicit BEGIN IMMEDIATE
transactions, enforcing 90-minute turn times, outlet operating windows,
best-fit table sizing, and Private Dining Room (PDR) rules.
"""

from __future__ import annotations

import re
import secrets
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from backend.ontology_engine import normalize_outlet_id

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "mercer_vine.db"
DEFAULT_TURN_TIME_MINUTES = 90
SLOT_INCREMENT_MINUTES = 30

OUTLET_CODE_PREFIX: dict[str, str] = {
    "nyc_soho": "NYC",
    "sf_jackson_sq": "SF",
    "chi_west_loop": "CHI",
    "mia_brickell": "MIA",
}


def hhmm_to_minutes(hhmm: str) -> int:
    """Parse 24h ('19:15', '19:15:00') or 12h ('7:15 PM', '7 PM') time strings to minutes."""
    raw = hhmm.strip()
    m12 = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?(?::\d{2})?\s*(am|pm)", raw, re.IGNORECASE)
    if m12:
        hours = int(m12.group(1))
        minutes = int(m12.group(2) or "0")
        meridiem = m12.group(3).lower()
        if not (1 <= hours <= 12 and 0 <= minutes <= 59):
            raise ValueError(f"Time out of range: '{hhmm}'")
        if meridiem == "pm" and hours != 12:
            hours += 12
        elif meridiem == "am" and hours == 12:
            hours = 0
        return hours * 60 + minutes

    parts = raw.split(":")
    if len(parts) not in (2, 3):
        raise ValueError(f"Invalid HH:MM time format: '{hhmm}'")
    hours, minutes = int(parts[0]), int(parts[1])
    if not (0 <= hours <= 23 and 0 <= minutes <= 59):
        raise ValueError(f"Time out of range: '{hhmm}'")
    return hours * 60 + minutes


def minutes_to_hhmm(total_minutes: int) -> str:
    hours, minutes = divmod(total_minutes, 60)
    return f"{hours:02d}:{minutes:02d}"


class TableSlot(BaseModel):
    table_id: str
    table_code: str
    section: str
    min_party_size: int
    max_party_size: int
    is_pdr: bool


class AvailabilityResult(BaseModel):
    outlet_id: str
    reservation_date: str
    requested_time: str
    party_size: int
    available: bool
    turn_time_minutes: int = DEFAULT_TURN_TIME_MINUTES
    available_tables: list[TableSlot] = Field(default_factory=list)
    alternative_times: list[str] = Field(default_factory=list)
    escalate_to_host: bool = False
    message: str


class ReservationRecord(BaseModel):
    confirmation_code: str
    outlet_id: str
    table_id: str
    table_code: str | None = None
    section: str | None = None
    guest_name: str
    guest_contact: str
    reservation_date: str
    start_time: str
    end_time: str
    party_size: int
    status: str
    special_requests: str = ""
    language: str = "en"
    created_at: str


class BookingResult(BaseModel):
    success: bool
    reservation: ReservationRecord | None = None
    alternative_times: list[str] = Field(default_factory=list)
    escalate_to_host: bool = False
    message: str


class OutletPolicy(BaseModel):
    id: str
    name: str
    city: str
    neighborhood: str
    cuisine: str
    address: str
    phone: str
    timezone: str
    open_time: str
    last_seating_time: str
    close_time: str
    turn_time_minutes: int
    dress_code: str
    valet_parking: str
    corkage_fee_usd: int
    pdr_capacity: int
    pdr_minimum_usd: int
    languages_supported: str
    policy_notes: str


class BookingEngine:
    """Concurrency-safe SQLite reservation engine with 90-minute turn times."""

    def __init__(self, db_path: Path | str = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        if not self.db_path.exists():
            raise FileNotFoundError(
                f"Database not found at {self.db_path}. Run `python data/seed_restaurants.py` first."
            )
        self._configure_wal()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA busy_timeout = 15000;")
        return conn

    def _configure_wal(self) -> None:
        conn = self._connect()
        try:
            conn.execute("PRAGMA journal_mode = WAL;")
        finally:
            conn.close()

    def get_outlet_policy(self, outlet_id: str) -> OutletPolicy | None:
        resolved = normalize_outlet_id(outlet_id) or outlet_id
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM outlets WHERE id = ?", (resolved,)).fetchone()
            return OutletPolicy(**dict(row)) if row else None
        finally:
            conn.close()

    def _get_service_window(
        self, conn: sqlite3.Connection, outlet_id: str, reservation_date: str
    ) -> dict[str, Any] | None:
        row = conn.execute(
            """
            SELECT i.open_time, i.last_seating_time, i.close_time, i.is_open, o.turn_time_minutes
            FROM inventory_dates i
            JOIN outlets o ON o.id = i.outlet_id
            WHERE i.outlet_id = ? AND i.service_date = ?
            """,
            (outlet_id, reservation_date),
        ).fetchone()
        return dict(row) if row else None

    def _find_free_tables(
        self,
        conn: sqlite3.Connection,
        outlet_id: str,
        reservation_date: str,
        start_minutes: int,
        end_minutes: int,
        party_size: int,
        prefer_pdr: bool = False,
        exclude_confirmation_code: str | None = None,
    ) -> list[TableSlot]:
        """Find eligible non-overlapping tables ordered by best fit."""
        params: list[Any] = [
            outlet_id,
            party_size,
            party_size,
            outlet_id,
            reservation_date,
            end_minutes,
            start_minutes,
        ]
        exclude_clause = ""
        if exclude_confirmation_code:
            exclude_clause = "AND r.confirmation_code != ?"
            params.append(exclude_confirmation_code)

        order_clause = (
            "ORDER BY t.is_pdr DESC, t.max_party_size ASC, t.table_code ASC"
            if prefer_pdr
            else "ORDER BY t.is_pdr ASC, t.max_party_size ASC, t.table_code ASC"
        )

        rows = conn.execute(
            f"""
            SELECT t.id, t.table_code, t.section, t.min_party_size, t.max_party_size, t.is_pdr
            FROM tables t
            WHERE t.outlet_id = ?
              AND t.min_party_size <= ?
              AND t.max_party_size >= ?
              AND NOT EXISTS (
                  SELECT 1
                  FROM reservations r
                  WHERE r.outlet_id = ?
                    AND r.table_id = t.id
                    AND r.reservation_date = ?
                    AND r.status = 'confirmed'
                    AND r.start_minutes < ?
                    AND r.end_minutes > ?
                    {exclude_clause}
              )
            {order_clause}
            """,
            params,
        ).fetchall()

        return [
            TableSlot(
                table_id=r["id"],
                table_code=r["table_code"],
                section=r["section"],
                min_party_size=r["min_party_size"],
                max_party_size=r["max_party_size"],
                is_pdr=bool(r["is_pdr"]),
            )
            for r in rows
        ]

    def _find_alternative_times(
        self,
        conn: sqlite3.Connection,
        outlet_id: str,
        reservation_date: str,
        requested_start: int,
        party_size: int,
        window: dict[str, Any],
        prefer_pdr: bool = False,
        exclude_confirmation_code: str | None = None,
        max_suggestions: int = 4,
    ) -> list[str]:
        open_min = hhmm_to_minutes(window["open_time"])
        last_min = hhmm_to_minutes(window["last_seating_time"])
        close_min = hhmm_to_minutes(window["close_time"])
        turn = int(window["turn_time_minutes"])

        candidates: list[int] = []
        slot = open_min
        while slot <= last_min and slot + turn <= close_min:
            if slot != requested_start:
                candidates.append(slot)
            slot += SLOT_INCREMENT_MINUTES

        candidates.sort(key=lambda s: abs(s - requested_start))
        alternatives: list[str] = []
        for cand in candidates:
            free = self._find_free_tables(
                conn=conn,
                outlet_id=outlet_id,
                reservation_date=reservation_date,
                start_minutes=cand,
                end_minutes=cand + turn,
                party_size=party_size,
                prefer_pdr=prefer_pdr,
                exclude_confirmation_code=exclude_confirmation_code,
            )
            if free:
                alternatives.append(minutes_to_hhmm(cand))
                if len(alternatives) >= max_suggestions:
                    break
        return alternatives

    def _max_outlet_capacity(self, conn: sqlite3.Connection, outlet_id: str) -> int:
        row = conn.execute(
            "SELECT COALESCE(MAX(max_party_size), 0) AS cap FROM tables WHERE outlet_id = ?",
            (outlet_id,),
        ).fetchone()
        return int(row["cap"]) if row else 0

    def check_availability(
        self,
        outlet_id: str,
        reservation_date: str,
        start_time: str,
        party_size: int,
        prefer_pdr: bool = False,
    ) -> AvailabilityResult:
        """Check live table availability for a given outlet, date, time, and party size."""
        resolved = normalize_outlet_id(outlet_id) or outlet_id
        if party_size < 1:
            return AvailabilityResult(
                outlet_id=resolved,
                reservation_date=reservation_date,
                requested_time=start_time,
                party_size=party_size,
                available=False,
                message="Party size must be at least 1 guest.",
            )

        try:
            req_start = hhmm_to_minutes(start_time)
        except ValueError as exc:
            return AvailabilityResult(
                outlet_id=resolved,
                reservation_date=reservation_date,
                requested_time=start_time,
                party_size=party_size,
                available=False,
                message=str(exc),
            )

        conn = self._connect()
        try:
            window = self._get_service_window(conn, resolved, reservation_date)
            if not window or not window["is_open"]:
                return AvailabilityResult(
                    outlet_id=resolved,
                    reservation_date=reservation_date,
                    requested_time=start_time,
                    party_size=party_size,
                    available=False,
                    message=f"No open dining inventory for {resolved} on {reservation_date}.",
                )

            max_cap = self._max_outlet_capacity(conn, resolved)
            if party_size > max_cap:
                return AvailabilityResult(
                    outlet_id=resolved,
                    reservation_date=reservation_date,
                    requested_time=start_time,
                    party_size=party_size,
                    available=False,
                    escalate_to_host=True,
                    message=(
                        f"Parties of {party_size} exceed our maximum table/PDR capacity ({max_cap}) "
                        f"at {resolved}. Escalating to our Private Events host."
                    ),
                )

            open_min = hhmm_to_minutes(window["open_time"])
            last_min = hhmm_to_minutes(window["last_seating_time"])
            close_min = hhmm_to_minutes(window["close_time"])
            turn = int(window["turn_time_minutes"])

            if req_start < open_min or req_start > last_min or req_start + turn > close_min:
                alternatives = self._find_alternative_times(
                    conn, resolved, reservation_date, req_start, party_size, window, prefer_pdr
                )
                return AvailabilityResult(
                    outlet_id=resolved,
                    reservation_date=reservation_date,
                    requested_time=start_time,
                    party_size=party_size,
                    available=False,
                    turn_time_minutes=turn,
                    alternative_times=alternatives,
                    message=(
                        f"{start_time} is outside seating hours "
                        f"({window['open_time']}–{window['last_seating_time']})."
                    ),
                )

            free_tables = self._find_free_tables(
                conn=conn,
                outlet_id=resolved,
                reservation_date=reservation_date,
                start_minutes=req_start,
                end_minutes=req_start + turn,
                party_size=party_size,
                prefer_pdr=prefer_pdr,
            )

            if free_tables:
                return AvailabilityResult(
                    outlet_id=resolved,
                    reservation_date=reservation_date,
                    requested_time=start_time,
                    party_size=party_size,
                    available=True,
                    turn_time_minutes=turn,
                    available_tables=free_tables,
                    message=f"{len(free_tables)} table(s) available at {start_time} for party of {party_size}.",
                )

            alternatives = self._find_alternative_times(
                conn, resolved, reservation_date, req_start, party_size, window, prefer_pdr
            )
            return AvailabilityResult(
                outlet_id=resolved,
                reservation_date=reservation_date,
                requested_time=start_time,
                party_size=party_size,
                available=False,
                turn_time_minutes=turn,
                alternative_times=alternatives,
                message=(
                    f"No tables available at {start_time} for party of {party_size}. "
                    + (
                        f"Nearest alternatives: {', '.join(alternatives)}."
                        if alternatives
                        else "No alternative slots remain for this date."
                    )
                ),
            )
        finally:
            conn.close()

    def _generate_confirmation_code(self, outlet_id: str) -> str:
        prefix = OUTLET_CODE_PREFIX.get(outlet_id, "MV")
        token = secrets.token_hex(3).upper()
        return f"MV-{prefix}-{token}"

    def create_reservation(
        self,
        outlet_id: str,
        guest_name: str,
        guest_contact: str,
        reservation_date: str,
        start_time: str,
        party_size: int,
        special_requests: str = "",
        language: str = "en",
        prefer_pdr: bool = False,
    ) -> BookingResult:
        """Atomically allocate the best-fit table and persist a reservation."""
        resolved = normalize_outlet_id(outlet_id) or outlet_id
        if party_size < 1:
            return BookingResult(success=False, message="Party size must be at least 1 guest.")
        if not guest_name.strip() or not guest_contact.strip():
            return BookingResult(success=False, message="Guest name and contact are required.")

        try:
            req_start = hhmm_to_minutes(start_time)
        except ValueError as exc:
            return BookingResult(success=False, message=str(exc))

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            window = self._get_service_window(conn, resolved, reservation_date)
            if not window or not window["is_open"]:
                conn.execute("ROLLBACK")
                return BookingResult(
                    success=False,
                    message=f"No open dining inventory for {resolved} on {reservation_date}.",
                )

            max_cap = self._max_outlet_capacity(conn, resolved)
            if party_size > max_cap:
                conn.execute("ROLLBACK")
                return BookingResult(
                    success=False,
                    escalate_to_host=True,
                    message=(
                        f"Parties of {party_size} exceed maximum capacity ({max_cap}) at {resolved}. "
                        "Escalating to Private Events host."
                    ),
                )

            open_min = hhmm_to_minutes(window["open_time"])
            last_min = hhmm_to_minutes(window["last_seating_time"])
            close_min = hhmm_to_minutes(window["close_time"])
            turn = int(window["turn_time_minutes"])
            req_end = req_start + turn

            if req_start < open_min or req_start > last_min or req_end > close_min:
                alternatives = self._find_alternative_times(
                    conn, resolved, reservation_date, req_start, party_size, window, prefer_pdr
                )
                conn.execute("ROLLBACK")
                return BookingResult(
                    success=False,
                    alternative_times=alternatives,
                    message=(
                        f"{start_time} is outside seating hours "
                        f"({window['open_time']}–{window['last_seating_time']})."
                    ),
                )

            free_tables = self._find_free_tables(
                conn=conn,
                outlet_id=resolved,
                reservation_date=reservation_date,
                start_minutes=req_start,
                end_minutes=req_end,
                party_size=party_size,
                prefer_pdr=prefer_pdr,
            )

            if not free_tables:
                alternatives = self._find_alternative_times(
                    conn, resolved, reservation_date, req_start, party_size, window, prefer_pdr
                )
                conn.execute("ROLLBACK")
                return BookingResult(
                    success=False,
                    alternative_times=alternatives,
                    message=f"No table available at {start_time} for party of {party_size}.",
                )

            chosen = free_tables[0]
            code = self._generate_confirmation_code(resolved)
            created_at = datetime.now(UTC).isoformat()
            norm_start = minutes_to_hhmm(req_start)

            conn.execute(
                """
                INSERT INTO reservations (
                    confirmation_code, outlet_id, table_id, guest_name, guest_contact,
                    reservation_date, start_time, start_minutes, end_minutes,
                    party_size, status, special_requests, language, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'confirmed', ?, ?, ?)
                """,
                (
                    code,
                    resolved,
                    chosen.table_id,
                    guest_name.strip(),
                    guest_contact.strip(),
                    reservation_date,
                    norm_start,
                    req_start,
                    req_end,
                    party_size,
                    special_requests.strip(),
                    language,
                    created_at,
                ),
            )
            conn.execute("COMMIT")

            record = ReservationRecord(
                confirmation_code=code,
                outlet_id=resolved,
                table_id=chosen.table_id,
                table_code=chosen.table_code,
                section=chosen.section,
                guest_name=guest_name.strip(),
                guest_contact=guest_contact.strip(),
                reservation_date=reservation_date,
                start_time=norm_start,
                end_time=minutes_to_hhmm(req_end),
                party_size=party_size,
                status="confirmed",
                special_requests=special_requests.strip(),
                language=language,
                created_at=created_at,
            )
            return BookingResult(
                success=True,
                reservation=record,
                message=(
                    f"Confirmed reservation {code} for {party_size} on {reservation_date} "
                    f"at {norm_start} (table {chosen.table_code}, {chosen.section})."
                ),
            )
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def get_reservation(self, confirmation_code: str) -> ReservationRecord | None:
        conn = self._connect()
        try:
            row = conn.execute(
                """
                SELECT r.*, t.table_code, t.section
                FROM reservations r
                JOIN tables t ON t.id = r.table_id
                WHERE r.confirmation_code = ?
                """,
                (confirmation_code.strip().upper(),),
            ).fetchone()
            if not row:
                return None
            return ReservationRecord(
                confirmation_code=row["confirmation_code"],
                outlet_id=row["outlet_id"],
                table_id=row["table_id"],
                table_code=row["table_code"],
                section=row["section"],
                guest_name=row["guest_name"],
                guest_contact=row["guest_contact"],
                reservation_date=row["reservation_date"],
                start_time=row["start_time"],
                end_time=minutes_to_hhmm(row["end_minutes"]),
                party_size=row["party_size"],
                status=row["status"],
                special_requests=row["special_requests"],
                language=row["language"],
                created_at=row["created_at"],
            )
        finally:
            conn.close()

    def modify_reservation(
        self,
        confirmation_code: str,
        new_date: str | None = None,
        new_time: str | None = None,
        new_party_size: int | None = None,
        special_requests: str | None = None,
        prefer_pdr: bool = False,
    ) -> BookingResult:
        """Atomically reschedule or resize an existing confirmed reservation."""
        code = confirmation_code.strip().upper()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT * FROM reservations WHERE confirmation_code = ?",
                (code,),
            ).fetchone()
            if not existing:
                conn.execute("ROLLBACK")
                return BookingResult(success=False, message=f"Reservation '{code}' not found.")
            if existing["status"] != "confirmed":
                conn.execute("ROLLBACK")
                return BookingResult(
                    success=False,
                    message=f"Reservation '{code}' is already {existing['status']} and cannot be modified.",
                )

            outlet_id = existing["outlet_id"]
            target_date = new_date or existing["reservation_date"]
            target_time = new_time or existing["start_time"]
            target_party = new_party_size if new_party_size is not None else int(existing["party_size"])
            target_requests = (
                special_requests.strip()
                if special_requests is not None
                else existing["special_requests"]
            )

            try:
                req_start = hhmm_to_minutes(target_time)
            except ValueError as exc:
                conn.execute("ROLLBACK")
                return BookingResult(success=False, message=str(exc))

            window = self._get_service_window(conn, outlet_id, target_date)
            if not window or not window["is_open"]:
                conn.execute("ROLLBACK")
                return BookingResult(
                    success=False,
                    message=f"No open dining inventory for {outlet_id} on {target_date}.",
                )

            open_min = hhmm_to_minutes(window["open_time"])
            last_min = hhmm_to_minutes(window["last_seating_time"])
            close_min = hhmm_to_minutes(window["close_time"])
            turn = int(window["turn_time_minutes"])
            req_end = req_start + turn

            if req_start < open_min or req_start > last_min or req_end > close_min:
                alternatives = self._find_alternative_times(
                    conn, outlet_id, target_date, req_start, target_party, window, prefer_pdr, code
                )
                conn.execute("ROLLBACK")
                return BookingResult(
                    success=False,
                    alternative_times=alternatives,
                    message=f"{target_time} is outside seating hours.",
                )

            free_tables = self._find_free_tables(
                conn=conn,
                outlet_id=outlet_id,
                reservation_date=target_date,
                start_minutes=req_start,
                end_minutes=req_end,
                party_size=target_party,
                prefer_pdr=prefer_pdr,
                exclude_confirmation_code=code,
            )
            if not free_tables:
                alternatives = self._find_alternative_times(
                    conn, outlet_id, target_date, req_start, target_party, window, prefer_pdr, code
                )
                conn.execute("ROLLBACK")
                return BookingResult(
                    success=False,
                    alternative_times=alternatives,
                    message=f"No table available for {target_party} on {target_date} at {target_time}.",
                )

            chosen = free_tables[0]
            norm_start = minutes_to_hhmm(req_start)
            conn.execute(
                """
                UPDATE reservations
                SET table_id = ?,
                    reservation_date = ?,
                    start_time = ?,
                    start_minutes = ?,
                    end_minutes = ?,
                    party_size = ?,
                    special_requests = ?
                WHERE confirmation_code = ?
                """,
                (
                    chosen.table_id,
                    target_date,
                    norm_start,
                    req_start,
                    req_end,
                    target_party,
                    target_requests,
                    code,
                ),
            )
            conn.execute("COMMIT")

            updated = ReservationRecord(
                confirmation_code=code,
                outlet_id=outlet_id,
                table_id=chosen.table_id,
                table_code=chosen.table_code,
                section=chosen.section,
                guest_name=existing["guest_name"],
                guest_contact=existing["guest_contact"],
                reservation_date=target_date,
                start_time=norm_start,
                end_time=minutes_to_hhmm(req_end),
                party_size=target_party,
                status="confirmed",
                special_requests=target_requests,
                language=existing["language"],
                created_at=existing["created_at"],
            )
            return BookingResult(
                success=True,
                reservation=updated,
                message=f"Updated reservation {code} to {target_date} at {norm_start} for {target_party}.",
            )
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def cancel_reservation(self, confirmation_code: str) -> BookingResult:
        """Atomically cancel a reservation and release its table slot."""
        code = confirmation_code.strip().upper()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT * FROM reservations WHERE confirmation_code = ?",
                (code,),
            ).fetchone()
            if not existing:
                conn.execute("ROLLBACK")
                return BookingResult(success=False, message=f"Reservation '{code}' not found.")
            if existing["status"] == "cancelled":
                conn.execute("ROLLBACK")
                return BookingResult(success=False, message=f"Reservation '{code}' is already cancelled.")

            conn.execute(
                "UPDATE reservations SET status = 'cancelled' WHERE confirmation_code = ?",
                (code,),
            )
            conn.execute("COMMIT")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

        cancelled_record = self.get_reservation(code)
        return BookingResult(
            success=True,
            reservation=cancelled_record,
            message=f"Reservation {code} has been cancelled.",
        )

    def find_overlapping_confirmed_bookings(self) -> list[tuple[str, str]]:
        """Audit helper returning any overlapping confirmed reservations on the same table."""
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT r1.confirmation_code AS c1, r2.confirmation_code AS c2
                FROM reservations r1
                JOIN reservations r2
                  ON r1.table_id = r2.table_id
                 AND r1.reservation_date = r2.reservation_date
                 AND r1.id < r2.id
                 AND r1.status = 'confirmed'
                 AND r2.status = 'confirmed'
                 AND r1.start_minutes < r2.end_minutes
                 AND r1.end_minutes > r2.start_minutes
                """
            ).fetchall()
            return [(r["c1"], r["c2"]) for r in rows]
        finally:
            conn.close()
