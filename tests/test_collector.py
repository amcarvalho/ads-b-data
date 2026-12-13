import unittest
from datetime import datetime, timedelta

from src.collector import Collector
from src.route_check import is_plausible

# approximate city positions
LONDON = (51.5, -0.12)
LHR, JFK = (51.47, -0.46), (40.64, -73.78)
OPO, LIS = (41.24, -8.68), (38.77, -9.13)
FRA, SIN, SYD = (50.03, 8.57), (1.36, 103.99), (-33.95, 151.18)


def plausible(origin, destination):
    return is_plausible(LONDON, origin, destination, 300, 0.1)


class RouteCheckTest(unittest.TestCase):
    def test_keeps_routes_that_pass_overhead(self):
        self.assertTrue(plausible(LHR, JFK))
        self.assertTrue(plausible(FRA, JFK))

    def test_rejects_routes_that_cannot_be_overhead(self):
        self.assertFalse(plausible(OPO, LIS))
        self.assertFalse(plausible(SIN, SYD))

    def test_rejects_what_cannot_be_checked(self):
        self.assertFalse(is_plausible(None, LHR, JFK, 300, 0.1))
        self.assertFalse(is_plausible(LONDON, None, JFK, 300, 0.1))


class Fake:
    """The database, plus what the fake feeder and API should answer."""

    def __init__(self):
        self.live, self.rows, self.route, self.known = {}, [], {}, True

    def is_there_a_recent_record(self, hex_code, since):
        return any(r[0] == hex_code and r[3] > since for r in self.rows)

    def insert_record(self, data, hex_code, route, callsign, seen_at):
        self.rows.append((hex_code, callsign, route, seen_at))


class Streamer:
    def __init__(self, fake):
        self.fake = fake
        self.heard = {'4CA000'}

    def fetch_data(self):
        return self.heard

    def fetch_aircraft_by_hex(self):
        return self.fake.live


class Api:
    def __init__(self, fake):
        self.fake = fake

    def fetch_data(self, hex_code):
        return {} if self.fake.known else None

    def fetch_route_by_callsign(self, callsign):
        return self.fake.route


def route(origin, destination):
    return {
        'departure_airport_code': 'AAAA', 'departure_airport_city': 'a', 'departure_airport_country': 'x',
        'arrival_airport_code': 'BBBB', 'arrival_airport_city': 'b', 'arrival_airport_country': 'y',
        'departure_position': origin, 'arrival_position': destination,
    }


class CollectorTest(unittest.TestCase):
    def setUp(self):
        self.fake = Fake()
        self.fake.route = route(LHR, JFK)
        self.streamer = Streamer(self.fake)
        self.clock = datetime(2026, 1, 1, 12, 0)
        self.collector = Collector(
            self.streamer, Api(self.fake), self.fake,
            record_window=timedelta(hours=1), callsign_wait=timedelta(minutes=5),
            receiver_position=LONDON, receiver_range_km=400,
            max_off_path_km=300, off_path_fraction=0.1,
            now=lambda: self.clock, pause=lambda s: None,
        )

    def cycle(self, minutes=0):
        self.clock += timedelta(minutes=minutes)
        self.collector.run_cycle()

    def known(self, callsign='RYR1AB'):
        self.fake.live = {'4CA000': {'callsign': callsign, 'position': LONDON}}

    def test_waits_for_callsign_and_keeps_first_seen_time(self):
        first = self.clock
        self.cycle()
        self.assertEqual(self.fake.rows, [])
        self.known()
        self.cycle(1)
        (_, callsign, saved, seen_at), = self.fake.rows
        self.assertEqual((callsign, saved['arrival_airport_code'], seen_at), ('RYR1AB', 'BBBB', first))
        self.assertNotIn('arrival_position', saved)

    def test_saves_without_route_after_the_wait_even_if_gone(self):
        self.cycle()
        self.streamer.heard = set()
        self.cycle(5)
        (_, callsign, saved, _), = self.fake.rows
        self.assertIsNone(callsign)
        self.assertIsNone(saved['departure_airport_code'])

    def test_callsign_without_position_is_checked_against_the_antenna(self):
        self.fake.live = {'4CA000': {'callsign': 'RYR1AB', 'position': None}}
        self.cycle()
        self.cycle(5)
        self.assertEqual(self.fake.rows[0][2]['departure_airport_code'], 'AAAA')

    def test_drops_implausible_route_but_keeps_callsign(self):
        self.fake.route = route(OPO, LIS)
        self.known('TAP1')
        self.cycle()
        self.assertEqual(self.fake.rows[0][1], 'TAP1')
        self.assertIsNone(self.fake.rows[0][2]['departure_airport_code'])

    def test_one_row_per_aircraft_per_hour(self):
        self.known()
        self.cycle()
        self.cycle(59)
        self.assertEqual(len(self.fake.rows), 1)
        self.cycle(2)
        self.assertEqual(len(self.fake.rows), 2)

    def test_unknown_aircraft_is_not_looked_up_every_cycle(self):
        self.fake.known = False
        self.known()
        self.cycle()
        self.fake.known = True
        self.cycle(1)
        self.assertEqual(self.fake.rows, [])
        self.cycle(10)
        self.assertEqual(len(self.fake.rows), 1)


if __name__ == '__main__':
    unittest.main()
