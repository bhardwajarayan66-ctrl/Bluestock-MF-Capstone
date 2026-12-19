# Mutual Fund Analytics

Bluestock MF Capstone: data ingestion, cleaning and a SQLite star schema for Indian mutual fund data.

## Day 1: Data ingestion

- `python data_ingestion.py` profiles every CSV in `data/raw` and validates AMFI codes
- `python live_nav_fetch.py` pulls NAV history from mfapi.in

## Day 2: Cleaning and SQLite database

Run in this order:

- `python scripts/clean_data.py` cleans the 10 raw CSVs in `data/raw` and writes them to `data/processed/` (cleaning counts go to `data/processed/cleaning_log.txt`)
- `python scripts/load_db.py` builds `bluestock_mf.db` from `schema.sql`, loads the cleaned CSVs with SQLAlchemy and checks row counts and foreign keys

Main files:

| File | Purpose |
|---|---|
| `schema.sql` | Star schema (dimension and fact tables, primary and foreign keys) |
| `queries.sql` | 10 analytical SQL queries |
| `data_dictionary.md` | Columns, data types, business definitions, source files and known data issues |
| `bluestock_mf.db` | SQLite database (13 tables) |


