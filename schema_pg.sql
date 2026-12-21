-- PostgreSQL schema for picframes: the SQLite schema as it stands after every migration in
-- db.init_db(), including the column order that ALTER TABLE ADD COLUMN produced (positional
-- INSERTs in db.py depend on it).
--
-- Foreign keys are deliberately NOT declared. SQLite ran with foreign_keys off, so the
-- application deletes child rows itself and the live data may hold orphans.
CREATE TABLE IF NOT EXISTS global_settings (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS devices (
    mac TEXT PRIMARY KEY, name TEXT, orientation TEXT, debug INTEGER,
    mode TEXT, shuffle INTEGER DEFAULT 0,
    flip_l INTEGER DEFAULT 0, flip_p INTEGER DEFAULT 0, images_json TEXT,
    hw_profile TEXT DEFAULT '',
    resolution TEXT DEFAULT NULL,
    fw_version TEXT DEFAULT NULL,
    show_fw INTEGER DEFAULT 0,
    repair_until INTEGER DEFAULT NULL,
    owner_id INTEGER DEFAULT 1);

CREATE TABLE IF NOT EXISTS crops (base TEXT PRIMARY KEY, l DOUBLE PRECISION, p DOUBLE PRECISION);

CREATE TABLE IF NOT EXISTS enabled (
    base TEXT PRIMARY KEY, l INTEGER, p INTEGER,
    title INTEGER DEFAULT 0,
    caption_mode TEXT DEFAULT 'none',
    description TEXT DEFAULT '');

CREATE TABLE IF NOT EXISTS image_order (base TEXT PRIMARY KEY, sort_order INTEGER, owner_id INTEGER DEFAULT 1);

CREATE TABLE IF NOT EXISTS users (
    id            SERIAL PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    is_admin      INTEGER DEFAULT 0,
    friend_code   TEXT UNIQUE DEFAULT NULL,
    created_at    TEXT DEFAULT to_char(now() AT TIME ZONE 'utc', 'YYYY-MM-DD HH24:MI:SS'));

CREATE TABLE IF NOT EXISTS friendships (
    user_id1 INTEGER NOT NULL, user_id2 INTEGER NOT NULL,
    PRIMARY KEY (user_id1, user_id2));

CREATE TABLE IF NOT EXISTS playlists (
    id             SERIAL PRIMARY KEY,
    name           TEXT NOT NULL,
    shuffle        INTEGER DEFAULT 0,
    sync           INTEGER DEFAULT 1,
    sleep_interval INTEGER DEFAULT 900,
    owner_id       INTEGER DEFAULT 1,
    resolution     TEXT DEFAULT NULL);

CREATE TABLE IF NOT EXISTS playlist_shares (
    playlist_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
    PRIMARY KEY (playlist_id, user_id));

CREATE TABLE IF NOT EXISTS playlist_images (
    playlist_id INTEGER NOT NULL, base TEXT NOT NULL, sort_order INTEGER DEFAULT 0,
    PRIMARY KEY (playlist_id, base));

CREATE TABLE IF NOT EXISTS playlist_devices (mac TEXT PRIMARY KEY, playlist_id INTEGER);

CREATE TABLE IF NOT EXISTS battery_history (mac TEXT NOT NULL, ts INTEGER NOT NULL, pct INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_battery_mac_ts ON battery_history (mac, ts);

CREATE TABLE IF NOT EXISTS pending_device_resets (mac TEXT PRIMARY KEY, created_at INTEGER NOT NULL);

CREATE TABLE IF NOT EXISTS image_edits (
    base TEXT PRIMARY KEY,
    crop_l_x DOUBLE PRECISION, crop_l_y DOUBLE PRECISION, crop_l_w DOUBLE PRECISION, crop_l_h DOUBLE PRECISION,
    crop_p_x DOUBLE PRECISION, crop_p_y DOUBLE PRECISION, crop_p_w DOUBLE PRECISION, crop_p_h DOUBLE PRECISION,
    hue_shift DOUBLE PRECISION DEFAULT 0, saturation DOUBLE PRECISION DEFAULT 1, value_adj DOUBLE PRECISION DEFAULT 1,
    r_gain DOUBLE PRECISION DEFAULT 1, g_gain DOUBLE PRECISION DEFAULT 1, b_gain DOUBLE PRECISION DEFAULT 1,
    bg_color TEXT DEFAULT '#ffffff',
    rotate INTEGER DEFAULT 0);

CREATE TABLE IF NOT EXISTS images (
    uuid TEXT PRIMARY KEY, original_filename TEXT NOT NULL, owner_id INTEGER DEFAULT 1);

CREATE TABLE IF NOT EXISTS playlist_entries (
    id          SERIAL PRIMARY KEY,
    playlist_id INTEGER NOT NULL,
    image_uuid  TEXT NOT NULL,
    position    INTEGER DEFAULT 0,
    title       TEXT NOT NULL DEFAULT '',
    crop_l_x DOUBLE PRECISION, crop_l_y DOUBLE PRECISION, crop_l_w DOUBLE PRECISION, crop_l_h DOUBLE PRECISION,
    crop_p_x DOUBLE PRECISION, crop_p_y DOUBLE PRECISION, crop_p_w DOUBLE PRECISION, crop_p_h DOUBLE PRECISION,
    hue_shift DOUBLE PRECISION DEFAULT 0, saturation DOUBLE PRECISION DEFAULT 1, value_adj DOUBLE PRECISION DEFAULT 1,
    r_gain DOUBLE PRECISION DEFAULT 1, g_gain DOUBLE PRECISION DEFAULT 1, b_gain DOUBLE PRECISION DEFAULT 1,
    bg_color TEXT DEFAULT '#ffffff',
    rotate INTEGER DEFAULT 0, enabled_l INTEGER DEFAULT 1, enabled_p INTEGER DEFAULT 1,
    crop_l43_x DOUBLE PRECISION DEFAULT NULL, crop_l43_y DOUBLE PRECISION DEFAULT NULL,
    crop_l43_w DOUBLE PRECISION DEFAULT NULL, crop_l43_h DOUBLE PRECISION DEFAULT NULL,
    crop_p34_x DOUBLE PRECISION DEFAULT NULL, crop_p34_y DOUBLE PRECISION DEFAULT NULL,
    crop_p34_w DOUBLE PRECISION DEFAULT NULL, crop_p34_h DOUBLE PRECISION DEFAULT NULL);
