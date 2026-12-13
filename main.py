import configparser
import logging
import os
from datetime import timedelta

from src.api import APIClient
from src.collector import Collector
from src.db import DatabaseManager
from src.network_stream import NetworkStreamer


def _read_config():
    config = configparser.ConfigParser()
    config.read('config.ini')
    return config


def _configure_logging(config):
    level_name = os.environ.get(
        'ADSB_LOG_LEVEL',
        config.get('General', 'log_level', fallback='INFO'),
    ).upper()
    logging.basicConfig(
        level=getattr(logging, level_name, logging.INFO),
        format='%(asctime)s %(levelname)s [%(name)s] %(message)s',
        datefmt='%Y-%m-%dT%H:%M:%S',
    )


def build_collector(config, db):
    streamer = NetworkStreamer()
    return Collector(
        streamer,
        APIClient(),
        db,
        record_window=timedelta(hours=config.getfloat('General', 'hours_since_last_record')),
        callsign_wait=timedelta(minutes=config.getfloat('General', 'callsign_wait_minutes')),
        # read from the feeder, so the antenna's location is not kept in this repository
        receiver_position=streamer.fetch_receiver_position(),
        receiver_range_km=config.getfloat('Route', 'receiver_range_km'),
        max_off_path_km=config.getfloat('Route', 'max_off_path_km'),
        off_path_fraction=config.getfloat('Route', 'off_path_fraction'),
    )


if __name__ == "__main__":
    config = _read_config()
    _configure_logging(config)
    collector = build_collector(config, DatabaseManager(os.environ['ADSB_DB_PASSWORD']))
    while True:
        collector.run_cycle()
