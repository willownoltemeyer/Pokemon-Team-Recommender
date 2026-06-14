# Pokémon Team Builder

This project includes a full data pipeline and interactive dashboard for building and analyzing Pokémon teams using PokéAPI data.

***

# Overview

* **ETL Script** → Loads Pokémon data into PostgreSQL
* **Dash App** → Builds and analyzes Pokémon teams
	* Supports **incremental loading** and **safe re-runs**

***

# Disclaimer

Due to inconsistencies within the API's structure, the following limitations exist for this project:
* Game versions are limited to Generation 8 and before
* Pokemon may be missing from a given game version
In order to correct this, the pokemon should be matched to game version using a custom function that takes multiple API features into account.

***


# Workflow

1. Run ETL → load data
2. Start Dash app
3. Build teams + analyze stats

***

# Setup

1. Add your database credentials:

```python
DB_REF = "your_ref"
DB_PASSWORD = "your_password"
```

2. Install dependencies:

```bash
pip install requests sqlalchemy psycopg2-binary pandas dash plotly
```

***

# Run ETL

```bash
python etl_script.py
```

### What it does:

* Creates tables (if needed)
* Loads Pokémon data (Gen 1–8)
* Populates types, version groups, and relationships
* Skips already-loaded data

***

# Run Dashboard

```bash
python dash_app.py
```

Open in browser:

```
http://localhost:8050
```

***

# Features

* Build Pokémon teams by game version
* Auto-generate teams with recommendation logic
* Radar chart of team stats
* Type weakness visualization
* Uses real matchup multipliers

***

# Key Highlights

* Incremental ETL (no duplicates)
* API retry + validation
* Relational PostgreSQL schema
* Interactive analytics dashboard

***
