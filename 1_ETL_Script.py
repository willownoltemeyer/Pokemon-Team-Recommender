from __future__ import annotations
import requests
import time
from sqlalchemy import create_engine, text
import os
from dotenv import load_dotenv

# ----------------------------
# CONFIG
# ----------------------------
load_dotenv()

DB_REF = os.getenv("DB_REF")
DB_PASSWORD = os.getenv("DB_PASSWORD")

DATABASE_URL = f"postgresql+psycopg2://postgres.{DB_REF}:{DB_PASSWORD}@aws-1-us-west-2.pooler.supabase.com:6543/postgres"
engine = create_engine(DATABASE_URL)

# Variables
EXPECTED_VERSION_GROUPS = 18
MAX_POKEMON_ID = 898

# ----------------------------
# SAFE REQUEST HANDLER
# ----------------------------
def safe_get(url, retries=3, delay=1):
    for attempt in range(retries):
        try:
            response = requests.get(url, timeout=10)
            response.raise_for_status()
            return response.json()

        except requests.exceptions.RequestException:
            print(f"⚠️ Error fetching {url} (attempt {attempt+1})")

            if attempt < retries - 1:
                time.sleep(delay)
            else:
                print(f"❌ Skipping {url}")
                return None

# ----------------------------
# HELPERS
# ----------------------------
def chunk_list(data, size=500):
    for i in range(0, len(data), size):
        yield data[i:i + size]


def format_display_name(name: str) -> str:
    return name.replace("-", " ").replace("_", " ").title()


def get_max_pokemon_id(conn):
    result = conn.execute(
        text("SELECT MAX(pokemon_id) FROM pokemon")
    ).scalar()
    return result if result is not None else 0

def version_groups_loaded(conn):
    result = conn.execute(
        text("SELECT COUNT(*) FROM version_group")
    ).scalar()
    return result >= EXPECTED_VERSION_GROUPS

def validate_pokemon_data(pokemon_rows):
    print("🔍 Running data validation...")

    if not pokemon_rows:
        print("❌ No Pokémon data to load!")
        return False

    ids = [p["pokemon_id"] for p in pokemon_rows]

    if len(ids) != len(set(ids)):
        print("❌ Duplicate Pokémon IDs detected!")
        return False

    print(f"✅ Validation passed ({len(pokemon_rows)} records)")
    return True


# ----------------------------
# EXTRACT
# ----------------------------

def fetch_new_pokemon(start_id, end_id):
    data = []
    if start_id >= MAX_POKEMON_ID:
        print(f"Skipping Pokemon load: {end_id} Pokemon already loaded")
        return

    skipped_count = 0
    
    print("🌐 Fetching Pokémon data...")

    for pid in range(start_id, end_id + 1):
        url = f"https://pokeapi.co/api/v2/pokemon/{pid}"
        r = safe_get(url)

        if not r:
            skipped_count += 1
            continue
        
        # ✅ ADD VALIDATION HERE
        if "id" not in r or "stats" not in r:
            print(f"⚠️ Invalid data for Pokémon {pid} — skipping")
            continue

        # ✅ Example null check
        if not r["stats"]:
            print(f"⚠️ Missing stats for Pokémon {pid} — skipping")
            continue

        data.append(r)

        if pid % 50 == 0:
            print(f"📦 Fetched Pokémon {pid}")

        time.sleep(0.2)

    # ✅ print once at end
    if skipped_count > 0:
        print(f"⚠️ Skipped {skipped_count} Pokémon")


    if len(data) == 0:
        print("❌ No valid Pokémon data collected")

    print(f"✅ Finished fetching {len(data)} Pokémon")
    return data

def fetch_version_groups(conn):
    vgroup_count = version_groups_loaded(conn)
    
    if vgroup_count == True:
        print("✅ Version groups already loaded — skipping API call")
        return

    print("🌐 Fetching version groups...")

    url = "https://pokeapi.co/api/v2/version-group"
    vg_list = safe_get(url)

    if not vg_list:
        return []

    vg_list = vg_list.get("results", [])

    detailed = []
    for i, vg in enumerate(vg_list, start=1):
        d = safe_get(vg["url"])

        if not d:
            continue

        detailed.append(d)
        if i % 10 == 0 or i == len(vg_list):
            print(f"📦 Fetched {i} out of {len(vg_list)} version groups")

        time.sleep(0.2)

    print(f"✅ Finished fetching {len(detailed)} version groups")
    return detailed

def fetch_types():
    url = "https://pokeapi.co/api/v2/type"
    results = requests.get(url).json()["results"]

    detailed = []
    for t in results:
        detailed.append(requests.get(t["url"]).json())

    return detailed

# ----------------------------
# SCHEMA
# ----------------------------
def create_schema(conn):
    print("🚀 Creating schema...")

    conn.execute(text("""
    CREATE TABLE IF NOT EXISTS pokemon (
        pokemon_id INT PRIMARY KEY,
        pokemon_name TEXT,
        display_name TEXT,
        sprite TEXT,
        hp INT,
        attack INT,
        defense INT,
        special_attack INT,
        special_defense INT,
        legendary_flag BOOLEAN
    );
    """))

    conn.execute(text("""
    CREATE TABLE IF NOT EXISTS type (
        type_id SERIAL PRIMARY KEY,
        type_name TEXT UNIQUE,
        display_name TEXT
    );
    """))

    conn.execute(text("""
    CREATE TABLE IF NOT EXISTS pokemon_to_type (
        pokemon_id INT,
        type_id INT,
        PRIMARY KEY (pokemon_id, type_id)
    );
    """))
    
    conn.execute(text("""
    CREATE TABLE IF NOT EXISTS version_group (
        version_id SERIAL PRIMARY KEY,
        version_group_name TEXT UNIQUE,
        display_name TEXT,
        region TEXT
    );
    """))

    conn.execute(text("""
    CREATE TABLE IF NOT EXISTS pokemon_to_pokedex (
        pokemon_id INT,
        version_id INT,
        PRIMARY KEY (pokemon_id, version_id)
    );
    """))
    
    conn.execute(text("""
    CREATE TABLE IF NOT EXISTS type_effectiveness (
        attacker_type INT,
        defender_type INT,
        effectiveness_multiplier FLOAT,
        PRIMARY KEY (attacker_type, defender_type)
    );
    """))

    print("✅ Schema ready")

# ----------------------------
# LOAD DATA
# ----------------------------
def load_all_data(conn):
    print("🚀 Starting data load...")

    # Get last loaded Pokémon
    start_id = get_max_pokemon_id(conn) + 1

    # Define end based on set max
    end_id = MAX_POKEMON_ID

    # prevent pointless call if already fully loaded
    if start_id >= MAX_POKEMON_ID:
        print(f"✅ All Pokémon up to {MAX_POKEMON_ID} already loaded — skipping")
        return

    print(f"🔵 Loading Pokémon from {start_id} to {end_id}")
 
    data = fetch_new_pokemon(start_id, end_id)
    species_cache = {}

    # ----------------------------
    # POKEMON
    # ----------------------------
    print("🧬 Loading Pokémon into database...")

    count = 0

    for d in data:

        if d["id"] >= 10000 or not d["is_default"]:
            continue

        if d["id"] not in species_cache:
            species = safe_get(
                f"https://pokeapi.co/api/v2/pokemon-species/{d['id']}"
            )

            if not species:
                continue

            species_cache[d["id"]] = species
            time.sleep(0.2)

        species = species_cache[d["id"]]

        if species["generation"]["name"] == "generation-ix":
            continue

        conn.execute(
            text("""
                INSERT INTO pokemon VALUES (
                    :id, :name, :display, :sprite,
                    :hp, :atk, :def, :spa, :spd, :legendary
                )
                ON CONFLICT DO NOTHING
            """),
            {
                "id": d["id"],
                "name": d["name"],
                "display": format_display_name(d["name"]),
                "sprite": d["sprites"]["front_default"],
                "hp": next(s["base_stat"] for s in d["stats"] if s["stat"]["name"] == "hp"),
                "atk": next(s["base_stat"] for s in d["stats"] if s["stat"]["name"] == "attack"),
                "def": next(s["base_stat"] for s in d["stats"] if s["stat"]["name"] == "defense"),
                "spa": next(s["base_stat"] for s in d["stats"] if s["stat"]["name"] == "special-attack"),
                "spd": next(s["base_stat"] for s in d["stats"] if s["stat"]["name"] == "special-defense"),
                "legendary": species["is_legendary"] or species["is_mythical"]
            }
        )

        count += 1

        if count % 100 == 0:
            print(f"📊 Inserted {count} Pokémon")

    print(f"✅ Total Pokémon inserted: {count}")

    # ----------------------------
    # VERSION GROUPS
    # ----------------------------
    
    vg_data = fetch_version_groups(conn)
    
    version_to_group = {}
    version_cache = {}

    if vg_data is not None:
        print("🎮 Loading version groups into database...")
        for vg in vg_data:

            if not vg:
                continue

            if vg["name"] == "scarlet-violet":
                continue

            if not vg["regions"]:
                continue

            for v in vg["versions"]:
                version_to_group[v["name"]] = vg["name"]

            region = vg["regions"][0]["name"]

            row = conn.execute(
                text("""
                    INSERT INTO version_group
                    (version_group_name, display_name, region)
                    VALUES (:n, :d, :r)
                    ON CONFLICT (version_group_name) DO NOTHING
                    RETURNING version_id
                """),
                {
                    "n": vg["name"],
                    "d": format_display_name(vg["name"]),
                    "r": region
                }
            ).fetchone()

            if row:
                version_cache[vg["name"]] = row[0]
            else:
                existing = conn.execute(
                    text("SELECT version_id FROM version_group WHERE version_group_name=:n"),
                    {"n": vg["name"]}
                ).fetchone()
                version_cache[vg["name"]] = existing[0]

        print(f"✅ Loaded {len(version_cache)} version groups")

    else:
        print("✅ All version groups already loaded")

    # ----------------------------
    # LINK POKEMON TO VERSIONS
    # ----------------------------
    print("🔗 Linking Pokémon to versions...")

    links = []

    fallback_map = {
        "generation-vi": ["x-y", "omega-ruby-alpha-sapphire"],
        "generation-vii": ["sun-moon", "ultra-sun-ultra-moon"],
        "generation-viii": ["sword-shield"],
    }

    for d in data:

        if d["id"] >= 10000 or not d["is_default"]:
            continue

        assigned = set()

        if d["game_indices"]:
            for g in d["game_indices"]:
                v = g["version"]["name"]

                vg = version_to_group.get(v)
                if not vg:
                    continue

                if vg in assigned:
                    continue

                vid = version_cache.get(vg)
                if not vid:
                    continue

                links.append({
                    "pokemon_id": d["id"],
                    "version_id": vid
                })

                assigned.add(vg)

        else:
            species = species_cache.get(d["id"])
            if not species:
                continue

            gen = species["generation"]["name"]

            for vg in fallback_map.get(gen, []):
                vid = version_cache.get(vg)
                if not vid:
                    continue

                links.append({
                    "pokemon_id": d["id"],
                    "version_id": vid
                })

    for i, chunk in enumerate(chunk_list(links), start=1):
        conn.execute(
            text("""
                INSERT INTO pokemon_to_pokedex
                VALUES (:pokemon_id, :version_id)
                ON CONFLICT DO NOTHING
            """),
            chunk
        )

        print(f"📦 Inserted relationship chunk {i}")

    print(f"✅ Linked {len(links)} Pokémon-version rows")

    # ----------------------------
    # TYPES
    # ----------------------------
    print("🔵 Loading types...")

    types = set()
    for d in data:
        for t in d["types"]:
            types.add(t["type"]["name"])

    for t in types:
        conn.execute(
            text("INSERT INTO type (type_name, display_name) VALUES (:name, :display_name) ON CONFLICT DO NOTHING"),
            {"name": t, "display_name": format_display_name(t)}
        )

    type_cache = {
        row.type_name: row.type_id
        for row in conn.execute(text("SELECT type_id, type_name FROM type"))
    }

    print("✅ Types loaded")

    # ----------------------------
    # ✅ TYPE EFFECTIVENESS
    # ----------------------------
    print("🔥 Examining type effectiveness...")

    existing_effectiveness = conn.execute(
        text("SELECT COUNT(*) FROM type_effectiveness")
    ).scalar()

    if existing_effectiveness > 0:
        print(f"⏭️ Skipping type effectiveness (already loaded)")
    else:
        print("🔥 Loading type effectiveness...")
        effectiveness = []

        for t in fetch_types():
            attacker = type_cache.get(t["name"])

            for d_rel in t["damage_relations"]["double_damage_to"]:
                defender = type_cache.get(d_rel["name"])

                if attacker and defender:
                    effectiveness.append({
                        "attacker_type": attacker,
                        "defender_type": defender,
                        "effectiveness_multiplier": 2.0
                    })

        for chunk in chunk_list(effectiveness):
            conn.execute(
                text("""
                    INSERT INTO type_effectiveness
                    VALUES (:attacker_type, :defender_type, :effectiveness_multiplier)
                    ON CONFLICT DO NOTHING
                """),
                chunk
            )

        print(f"✅ Loaded {len(effectiveness)} effectiveness rows")

    # ----------------------------
    # ✅ POKEMON → TYPE RELATIONSHIP
    # ----------------------------
    print("🔗 Linking Pokémon to types...")

    type_links = []

    for d in data:
        for t in d["types"]:
            type_name = t["type"]["name"]

            if type_name in type_cache:
                type_links.append({
                    "pokemon_id": d["id"],
                    "type_id": type_cache[type_name]
                })

    for i, chunk in enumerate(chunk_list(type_links), start=1):
        conn.execute(
            text("""
                INSERT INTO pokemon_to_type
                VALUES (:pokemon_id, :type_id)
                ON CONFLICT DO NOTHING
            """),
            chunk
        )
        print(f"📦 Inserted pokemon-type chunk {i}")

    print(f"✅ Linked {len(type_links)} Pokémon-type rows")

# ----------------------------
# MAIN
# ----------------------------
def main():
    with engine.begin() as conn:
        create_schema(conn)
        load_all_data(conn)


if __name__ == "__main__":
    main()
    print("✅ Data load complete")
