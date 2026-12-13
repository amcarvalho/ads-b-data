import logging
import socket
import configparser
import time
import requests
from src.adsb_normalize import normalize_callsign, normalize_mode_s_hex

logger = logging.getLogger(__name__)


class NetworkStreamer:
    def __init__(self):
        config = configparser.ConfigParser()
        config.read('config.ini')
        self.host = config.get('NetworkStreamer', 'adsb_host')
        self.port = int(config.get('NetworkStreamer', 'adsb_port'))
        self.lines_to_fetch = int(config.get('NetworkStreamer', 'lines_to_fetch'))
        self.feeder_aircraft_url = config.get('NetworkStreamer', 'feeder_aircraft_url', fallback='')
        self.feeder_timeout_seconds = int(config.get('NetworkStreamer', 'feeder_timeout_seconds', fallback='10'))


    def fetch_data(self) -> set:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        # keep trying to connect until successful
        while True:
            try:
                s.connect((self.host, self.port))
                break
            except ConnectionRefusedError:
                print(f"Connection to {self.host}:{self.port} refused, retrying in 60s...")
                time.sleep(60)
        i = 0
        results = set()
        try:
            while i < self.lines_to_fetch:
                data = s.recv(1024)
                if not data:
                    break
                csv_line = data.decode('utf-8')
                csv_list = csv_line.split(',')
                try:
                    raw_hex = csv_list[4]
                    hex_code = normalize_mode_s_hex(raw_hex)
                    if hex_code:
                        results.add(hex_code)
                    i = i + 1
                except IndexError:
                    print("Skipping invalid record ...")
        finally:
            s.close()

        return results

    
    def fetch_test_data(self) -> list:
        return list(('780AAB', '4CA24E', '3C65D5'))


    def fetch_aircraft_by_hex(self) -> dict:
        """What the feeder currently knows: {hex: {'callsign': str or None, 'position': (lat, lon) or None}}."""
        if not self.feeder_aircraft_url:
            return {}
        try:
            response = requests.get(self.feeder_aircraft_url, timeout=self.feeder_timeout_seconds)
            if response.status_code != 200:
                logger.warning('Feeder API call failed with status code %s', response.status_code)
                return {}
            aircraft_by_hex = {}
            for entry in response.json().get('aircraft', []):
                hex_code = normalize_mode_s_hex(entry.get('hex') or '')
                if not hex_code:
                    continue
                callsign = normalize_callsign(entry.get('flight') or entry.get('callsign') or '')
                lat, lon = entry.get('lat'), entry.get('lon')
                aircraft_by_hex[hex_code] = {
                    'callsign': callsign or None,
                    'position': None if lat is None or lon is None else (lat, lon),
                }
            return aircraft_by_hex
        except Exception:
            logger.exception('Failed to fetch aircraft from feeder endpoint')
            return {}


    def fetch_receiver_position(self):
        """(lat, lon) of the antenna from the feeder's receiver.json, or None."""
        if not self.feeder_aircraft_url:
            return None
        url = self.feeder_aircraft_url.rsplit('/', 1)[0] + '/receiver.json'
        try:
            receiver = requests.get(url, timeout=self.feeder_timeout_seconds).json()
            return (float(receiver['lat']), float(receiver['lon']))
        except Exception:
            logger.warning('No receiver position from the feeder; routes need an aircraft position')
            return None
