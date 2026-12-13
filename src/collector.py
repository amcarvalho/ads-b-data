"""Turns aircraft heard by the receiver into flight rows.

An aircraft's callsign is often not decoded when it is first heard, so a new aircraft
is held as "pending" until the callsign arrives (or a time limit passes) and only then
saved, stamped with the time it was first heard.
"""
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Dict, Optional, Tuple

from src.adsb_normalize import normalize_mode_s_hex
from src.route_check import is_plausible

logger = logging.getLogger(__name__)

ROUTE_FIELDS = (
    'departure_airport_code',
    'departure_airport_city',
    'departure_airport_country',
    'arrival_airport_code',
    'arrival_airport_city',
    'arrival_airport_country',
)
# how long to leave an aircraft alone after ADSBDB could not describe it
UNKNOWN_AIRCRAFT_RETRY = timedelta(minutes=10)


@dataclass
class Pending:
    first_seen: datetime
    callsign: Optional[str] = None
    position: Optional[Tuple[float, float]] = None


def _is_icao_code(value: Optional[str]) -> bool:
    if not value:
        return False
    code = value.strip().upper()
    return len(code) == 4 and code.isalpha()


class Collector:
    def __init__(
        self,
        streamer,
        api,
        db,
        *,
        record_window: timedelta,
        callsign_wait: timedelta,
        receiver_position: Optional[Tuple[float, float]],
        receiver_range_km: float,
        max_off_path_km: float,
        off_path_fraction: float,
        now=datetime.now,
        pause=time.sleep,
    ):
        self.streamer = streamer
        self.api = api
        self.db = db
        self.record_window = record_window
        self.callsign_wait = callsign_wait
        self.receiver_position = receiver_position
        self.receiver_range_km = receiver_range_km
        self.max_off_path_km = max_off_path_km
        self.off_path_fraction = off_path_fraction
        self.now = now
        self.pause = pause
        self.pending: Dict[str, Pending] = {}
        self.unknown_until: Dict[str, datetime] = {}

    def run_cycle(self) -> None:
        heard = {normalize_mode_s_hex(h) for h in self.streamer.fetch_data()}
        live = self.streamer.fetch_aircraft_by_hex()
        now = self.now()
        self.unknown_until = {h: t for h, t in self.unknown_until.items() if t > now}

        for hex_code in heard:
            if not hex_code or hex_code in self.pending or hex_code in self.unknown_until:
                continue
            if not self.db.is_there_a_recent_record(hex_code, now - self.record_window):
                self.pending[hex_code] = Pending(first_seen=now)

        # every pending aircraft, including ones that have since flown out of range
        for hex_code, pending in list(self.pending.items()):
            state = live.get(hex_code, {})
            pending.callsign = state.get('callsign') or pending.callsign
            pending.position = state.get('position') or pending.position
            waited = now - pending.first_seen >= self.callsign_wait
            if (pending.callsign and pending.position) or waited:
                self._save(hex_code, pending)

        logger.info('Cycle: heard=%d, waiting for callsign or position=%d', len(heard), len(self.pending))

    def _save(self, hex_code: str, pending: Pending) -> None:
        data = self.api.fetch_data(hex_code)
        if data is None:
            self.unknown_until[hex_code] = self.now() + UNKNOWN_AIRCRAFT_RETRY
        else:
            route = self._route_for(hex_code, pending)
            self.db.insert_record(data, hex_code, route, pending.callsign, pending.first_seen)
            logger.info(
                'Inserted hex=%s callsign=%r dep=%s arr=%s',
                hex_code,
                pending.callsign,
                route['departure_airport_code'],
                route['arrival_airport_code'],
            )
        del self.pending[hex_code]
        self.pause(1)  # be polite to ADSBDB

    def _route_for(self, hex_code: str, pending: Pending) -> Dict[str, Optional[str]]:
        empty = dict.fromkeys(ROUTE_FIELDS)
        if not pending.callsign:
            return empty
        route = self.api.fetch_route_by_callsign(pending.callsign)
        if not (_is_icao_code(route.get('departure_airport_code'))
                and _is_icao_code(route.get('arrival_airport_code'))):
            return empty

        position, slack = pending.position, 0.0
        if position is None:
            # not heard a position: it was still within range of the antenna
            position, slack = self.receiver_position, self.receiver_range_km
        if not is_plausible(
            position,
            route.get('departure_position'),
            route.get('arrival_position'),
            self.max_off_path_km + slack,
            self.off_path_fraction,
        ):
            logger.info(
                'Dropping implausible route: hex=%s callsign=%r dep=%s arr=%s',
                hex_code,
                pending.callsign,
                route['departure_airport_code'],
                route['arrival_airport_code'],
            )
            return empty
        return {field: route.get(field) for field in ROUTE_FIELDS}
