import dash
from dash import dcc, html, Input, Output, State
import pandas as pd
from sqlalchemy import create_engine
import plotly.graph_objects as go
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

# ----------------------------
# RECOMMENDER WEIGHTS
# ----------------------------
WEIGHTS = {
    "same_type_penalty": -2,
    "coverage_bonus": 1.75,
    "stat_weight": 0.25
}

# ----------------------------
# LOAD VERSION GROUPS
# ----------------------------
versions_df = pd.read_sql("""
SELECT version_id, display_name
FROM version_group
ORDER BY version_id
""", engine)

version_options = [
    {"label": row["display_name"], "value": row["version_id"]}
    for _, row in versions_df.iterrows()
]

# ----------------------------
# LOAD DATA FOR RECOMMENDER
# ----------------------------
pokemon_stats_df = pd.read_sql("""
SELECT pokemon_id, display_name, sprite,
       hp, attack, defense, special_attack, special_defense
FROM pokemon
""", engine)

pokemon_types_df = pd.read_sql("""
SELECT pt.pokemon_id, t.type_name, t.type_id
FROM pokemon_to_type pt
JOIN type t ON t.type_id = pt.type_id
""", engine)

type_eff_df = pd.read_sql("""
SELECT attacker_type, defender_type, effectiveness_multiplier
FROM type_effectiveness
""", engine)

# ----------------------------
# TYPE COLORS (FOR BADGES)
# ----------------------------

TYPE_COLORS = {
    "normal": "#A8A77A",
    "fire": "#EE8130",
    "water": "#6390F0",
    "electric": "#F7D02C",
    "grass": "#7AC74C",
    "ice": "#96D9D6",
    "fighting": "#C22E28",
    "poison": "#A33EA1",
    "ground": "#E2BF65",
    "flying": "#A98FF3",
    "psychic": "#F95587",
    "bug": "#A6B91A",
    "rock": "#B6A136",
    "ghost": "#735797",
    "dragon": "#6F35FC",
    "dark": "#705746",
    "steel": "#B7B7CE",
    "fairy": "#D685AD"
}

# ----------------------------
# STAT PERCENTILES
# ----------------------------
stat_columns = ["hp", "attack", "defense", "special_attack", "special_defense"]

for col in stat_columns:
    pokemon_stats_df[col + "_pct"] = pd.qcut(
        pokemon_stats_df[col], 10, labels=False, duplicates="drop"
    )

# ----------------------------
# RECOMMENDER FUNCTIONS (UNCHANGED)
# ----------------------------
def score_pokemon(candidate_id, selected_ids):
    score = 0

    # --- Get candidate types ---
    candidate_types = set(
        pokemon_types_df[pokemon_types_df["pokemon_id"] == candidate_id]["type_name"]
    )

    # --- SAME-TYPE PENALTY (handles dual-types properly) ---
    for sid in selected_ids:
        if sid is None:
            continue

        team_types = set(
            pokemon_types_df[pokemon_types_df["pokemon_id"] == sid]["type_name"]
        )

        overlap = candidate_types.intersection(team_types)

        # Penalize for each overlapping type
        if overlap:
            score += WEIGHTS["same_type_penalty"] * len(overlap)

    # --- COVERAGE BONUS ---
    # Reward candidate if it introduces NEW types to the team
    team_all_types = set()
    for sid in selected_ids:
        if sid is None:
            continue

        team_types = set(
            pokemon_types_df[pokemon_types_df["pokemon_id"] == sid]["type_name"]
        )
        team_all_types.update(team_types)

    new_types = candidate_types - team_all_types
    score += len(new_types) * WEIGHTS["coverage_bonus"]

    # --- STAT SCORE (percentile-based) ---
    stats_row = pokemon_stats_df[pokemon_stats_df["pokemon_id"] == candidate_id]
    if not stats_row.empty:
        stat_score = stats_row[
            ["hp_pct", "attack_pct", "defense_pct", "special_attack_pct", "special_defense_pct"]
        ].mean(axis=1).values[0]

        score += stat_score * WEIGHTS["stat_weight"]
    return score


def recommend_team(selected_ids, available_ids):
    team = list(selected_ids)  # evolving team

    while len(team) < 6:
        candidates = [pid for pid in available_ids if pid not in team]

        if not candidates:
            break

        best_score = float("-inf")
        best_candidate = None

        for pid in candidates:
            score = score_pokemon(pid, team)  # ✅ use FULL evolving team

            if score > best_score:
                best_score = score
                best_candidate = pid

        if best_candidate is None:
            break

        team.append(best_candidate)

    return team

def evaluate_team(team_ids):
    # Remove empty slots
    team_ids = [pid for pid in team_ids if pid is not None]

    if not team_ids:
        return None

    team_stats = pokemon_stats_df[
        pokemon_stats_df["pokemon_id"].isin(team_ids)
    ]

    # --- Raw averages ---
    avg_stats = team_stats[
        ["hp", "attack", "defense", "special_attack", "special_defense"]
    ].mean()

    # --- Percentile-based score ---
    pct_stats = team_stats[
        ["hp_pct", "attack_pct", "defense_pct", "special_attack_pct", "special_defense_pct"]
    ].mean()

    overall_score = pct_stats.mean()

    # --- Simple rating buckets ---
    if overall_score >= 8:
        rating = "Elite"
    elif overall_score >= 6:
        rating = "Strong"
    elif overall_score >= 4:
        rating = "Balanced"
    else:
        rating = "Weak"

    return {
        "avg_stats": avg_stats.to_dict(),
        "pct_stats": pct_stats.to_dict(),
        "overall_score": float(overall_score),
        "rating": rating,
        "team_size": len(team_ids)
    }


def calculate_team_weakness(team_ids):
    team_ids = [pid for pid in team_ids if pid is not None]

    if not team_ids:
        return None

    # Start all types at 0
    all_types = pokemon_types_df["type_name"].unique()
    weakness_scores = {t: 0 for t in all_types}

    for pid in team_ids:
        mon_types = pokemon_types_df[
            pokemon_types_df["pokemon_id"] == pid
        ][["type_name", "type_id"]]

        for _, atk_row in pokemon_types_df[["type_name", "type_id"]].drop_duplicates().iterrows():
            attack_type = atk_row["type_name"]
            attack_type_id = atk_row["type_id"]

            multiplier = 1.0

            for _, def_row in mon_types.iterrows():
                defend_type_id = def_row["type_id"]

                match = type_eff_df[
                    (type_eff_df["attacker_type"] == attack_type_id) &
                    (type_eff_df["defender_type"] == defend_type_id)
                ]

                if not match.empty:
                    multiplier *= match["effectiveness_multiplier"].values[0]

            # ✅ Scoring logic
            if multiplier > 1:
                weakness_scores[attack_type] += 1
            elif multiplier < 1:
                weakness_scores[attack_type] -= 1
            # neutral = 0 change

    return weakness_scores

# ----------------------------
# TEAM CARD DISPLAY (NEW)
# ----------------------------
def create_card(pid):
    if pid is None:
        return html.Div("Empty", style={"color": "#64748b", "textAlign": "center"})

    row = pokemon_stats_df[pokemon_stats_df["pokemon_id"] == pid].iloc[0]

    types = pokemon_types_df[
        pokemon_types_df["pokemon_id"] == pid
    ]["type_name"]

    badges = [
        html.Span(
            t.title(),
            style={
                "backgroundColor": TYPE_COLORS.get(t, "#475569"),
                "padding": "4px 8px",
                "borderRadius": "8px",
                "color": "white",
                "marginRight": "4px",
                "fontSize": "11px"
            }
        ) for t in types
    ]

    return html.Div(
        style={
            "backgroundColor": "#1e293b",
            "borderRadius": "10px",
            "padding": "10px",
            "textAlign": "center",
            "width": "120px"
        },
        children=[
            html.Img(src=row["sprite"], style={"width": "80px"}),
            html.Div(row["display_name"], style={"color": "white", "marginTop": "5px"}),
            html.Div(badges, style={"marginTop": "5px"})
        ]
    )

# ----------------------------
# DASH APP (AESTHETIC ONLY)
# ----------------------------
app = dash.Dash(__name__)

app.layout = html.Div(
    style={
        "backgroundColor": "#0f172a",
        "minHeight": "100vh",
        "padding": "40px",
        "fontFamily": "Arial"
    },
    children=[

        html.Div(
            style={
                "display": "flex",
                "gap": "40px",
                "alignItems": "flex-start"
            },
            children=[

                # ✅ LEFT COLUMN (your existing UI)
                html.Div(
                    style={
                        "flex": "2",  # wider
                        "maxWidth": "800px",
                        "backgroundColor": "#020617",
                        "padding": "30px",
                        "borderRadius": "12px",
                        "boxShadow": "0 0 15px rgba(0,0,0,0.6)"
                    },
                    children=[

                        html.H1(
                            "Pokémon Team Builder",
                            style={"color": "white", "textAlign": "center"}
                        ),

                        dcc.Dropdown(
                            id="version-dropdown",
                            options=version_options,
                            placeholder="Select Game",
                            style={"marginBottom": "10px"}
                        ),

                        dcc.Checklist(
                            id="legendary-toggle",
                            options=[
                                {
                                    "label": html.Span(
                                        "Include Legendary Pokémon",
                                        style={"color": "white"}
                                    ),
                                    "value": "include"
                                }
                            ],
                            value=["include"]
                        ),

                        html.Div([
                            dcc.Dropdown(id=f"slot-{i}", placeholder=f"Slot {i}")
                            for i in range(1, 7)
                        ], style={"marginTop": "15px"}),

                        html.Button(
                            "Recommend Team",
                            id="recommend-btn",
                            n_clicks=0,
                            style={
                                "backgroundColor": "#3b82f6",
                                "color": "white",
                                "marginTop": "20px",
                                "width": "100%",
                                "padding": "12px",
                                "borderRadius": "8px",
                                "border": "none",
                                "fontSize": "16px"
                            }
                        ),

                        html.H3(
                            "Your Team",
                            style={"color": "white", "marginTop": "25px"}
                        ),

                        html.Div(
                            id="team-display",
                            style={
                                "display": "flex",
                                "justifyContent": "space-between",
                                "marginTop": "10px"
                            }
                        ),
                    ]
                ),

                # ✅ RIGHT COLUMN (charts moved here)
                html.Div(
                    style={
                        "flex": "1",
                        "display": "flex",
                        "flexDirection": "column",
                        "gap": "30px",
                        "borderLeft": "1px solid #334155",
                        "paddingLeft": "20px"
                    },
                    children=[

                        html.Div(
                            id="team-stats-display",
                            style={
                                "color": "white"
                            }
                        ),

                        html.Div(
                            id="weakness-chart",
                            style={}
                        )
                    ]
                )

            ]
        )
    ]
)

# ----------------------------
# TEAM DISPLAY CALLBACK (NEW)
# ----------------------------
@app.callback(
    Output("team-display", "children"),
    [Input(f"slot-{i}", "value") for i in range(1, 7)]
)
def update_team_display(*slots):
    return [create_card(pid) for pid in slots]


# Team Stats
@app.callback(
    Output("team-stats-display", "children"),
    [Input(f"slot-{i}", "value") for i in range(1, 7)]
)
def update_team_stats(*slots):

    team_ids = [pid for pid in slots if pid is not None]

    if not team_ids:
        return "No team selected"

    team_df = pokemon_stats_df[
        pokemon_stats_df["pokemon_id"].isin(team_ids)
    ]

    stat_cols = ["hp", "attack", "defense", "special_attack", "special_defense"]
    stat_labels = ["HP", "Atk", "Def", "SpA", "SpD"]

    fig = go.Figure()


    # ✅ Individual Pokémon traces
    for _, row in team_df.iterrows():
        values = [row[f"{col}_pct"] for col in stat_cols]
        values += values[:1]

        fig.add_trace(go.Scatterpolar(
            r=values,
            theta=stat_labels + [stat_labels[0]],
            fill='none',
            name=row["display_name"],
            opacity=1,
            line=dict(width=3)
        ))

    # Dark theme
    fig.update_layout(
        title="Team Stat Profile",

        paper_bgcolor="#0f172a",
        font=dict(color="white"),

        polar=dict(
            bgcolor="#0f172a",

            radialaxis=dict(
                visible=True,
                range=[0, 9],

                gridcolor="#475569",   # brighter grid
                linecolor="#94a3b8",   # axis line visible
                tickfont=dict(color="white")
            ),

            angularaxis=dict(
                tickfont=dict(color="white"),
                linecolor="#94a3b8"   # category spokes visible
            )
        ),

        legend=dict(
            font=dict(color="white")
        )
    )

    return dcc.Graph(figure=fig)


# Type Weakness 
@app.callback(
    Output("weakness-chart", "children"),
    [Input(f"slot-{i}", "value") for i in range(1, 7)]
)
def update_weakness_chart(*slots):

    weakness_scores = calculate_team_weakness(slots)

    if weakness_scores is None:
        return "No team selected"

    import plotly.graph_objects as go

    # ✅ Sort by biggest problem (highest weakness first)
    sorted_items = sorted(
        weakness_scores.items(),
        key=lambda x: x[1],
        reverse=True
    )

    types = [item[0].capitalize() for item in sorted_items]
    values = [item[1] for item in sorted_items]

    # ✅ Use your TYPE_COLORS mapping
    colors = [
        TYPE_COLORS.get(t.lower(), "gray")
        for t in types
    ]

    fig = go.Figure()

    fig.add_trace(go.Bar(
        x=types,
        y=values,
        marker_color=colors
    ))

    # ✅ Add reference line at neutral
    fig.add_hline(y=0, line_color="white")

    fig.update_layout(
        title="Team Type Weakness Profile",
        xaxis_title="Attack Type",
        yaxis_title="Net Weakness (Positive = Bad)",
        xaxis_tickangle=-45,

        paper_bgcolor="#0f172a",
        plot_bgcolor="#0f172a",
        font=dict(color="white"),

        xaxis=dict(
            showgrid=False,
            zeroline=False
        ),
        yaxis=dict(
            showgrid=True,
            gridcolor="#334155",  # subtle dark grid lines
            zeroline=True,
            zerolinecolor="white"
        )
    )






    return dcc.Graph(figure=fig)



# ----------------------------
# ORIGINAL CALLBACK
# ----------------------------
@app.callback(
    [Output(f"slot-{i}", "options") for i in range(1, 7)],
    Input("version-dropdown", "value")
)
def update_pokemon_dropdowns(version_id):

    if version_id is None:
        return [[] for _ in range(6)]

    pokemon_df = pd.read_sql("""
        SELECT DISTINCT p.pokemon_id, p.display_name
        FROM pokemon p
        JOIN pokemon_to_pokedex ptp
            ON ptp.pokemon_id = p.pokemon_id
        WHERE ptp.version_id = %(version_id)s
        ORDER BY p.display_name
    """, engine, params={"version_id": version_id})

    options = [
        {"label": row["display_name"], "value": row["pokemon_id"]}
        for _, row in pokemon_df.iterrows()
    ]

    return [options for _ in range(6)]

# ----------------------------
# BUTTON RECOMMENDER CALLBACK
# ----------------------------

from dash import State

@app.callback(
    [Output(f"slot-{i}", "value") for i in range(1, 7)],
    Input("recommend-btn", "n_clicks"),
    [State(f"slot-{i}", "value") for i in range(1, 7)] +
    [State("legendary-toggle", "value"),
     State("version-dropdown", "value")]
)

def run_recommender(n_clicks, *inputs):

    if not n_clicks:
        return inputs[:6]

    *slot_values, legendary_toggle, version_id = inputs

    if version_id is None:
        return slot_values

    include_legendary = "include" in (legendary_toggle or [])

    # ✅ FIX: keep BOTH versions
    selected_ids_clean = [v for v in slot_values if v is not None]  # for recommender
    selected_ids_full = list(slot_values)  # for slot context (if needed later)

    available_df = pd.read_sql("""
        SELECT DISTINCT p.pokemon_id, p.legendary_flag
        FROM pokemon_to_pokedex ptp
        JOIN pokemon p ON p.pokemon_id = ptp.pokemon_id
        WHERE ptp.version_id = %(version_id)s
    """, engine, params={"version_id": version_id})

    if not include_legendary:
        available_df = available_df[available_df["legendary_flag"] == False]

    available_ids = set(available_df["pokemon_id"])

    # ✅ IMPORTANT: pass CLEAN list here
    team = recommend_team(selected_ids_clean, available_ids)

    filled = []
    used = set(selected_ids_clean)

    for i in range(6):
        if slot_values[i] is not None:
            filled.append(slot_values[i])
        else:
            for pid in team:
                if pid not in used:
                    filled.append(pid)
                    used.add(pid)
                    break
            else:
                filled.append(None)

    return filled


# ----------------------------
# RUN
# ----------------------------
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8050, debug=True, use_reloader=False)
