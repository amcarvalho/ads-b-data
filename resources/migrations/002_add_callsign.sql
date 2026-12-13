ALTER TABLE adsb_data.adsb_data
ADD COLUMN IF NOT EXISTS callsign VARCHAR(16);
