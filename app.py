import pandas as pd
import json
import plotly.express as px
import plotly.graph_objects as go
from dash import Dash, html, dcc, Input, Output, State, ctx, no_update
import os
import sys
import warnings

warnings.filterwarnings("ignore")

# ==========================================
# 1. DATEN LADEN & VORBEREITEN
# ==========================================
print("\n--- SYSTEM-START ---")
current_dir = os.getcwd()

def find_file(keyword, extension):
    for root, dirs, files in os.walk(current_dir):
        for file in files:
            if keyword.lower() in file.lower() and file.endswith(extension):
                return os.path.join(root, file)
    return None

def load_smart_csv(keyword):
    filepath = find_file(keyword, ".csv")
    if not filepath: return pd.DataFrame()
    
    # Wir probieren systematisch alle sinnvollen Kombinationen durch
    attempts = [
        {'sep': ',', 'encoding': 'utf-8'},
        {'sep': ';', 'encoding': 'utf-8'},       # WICHTIG: Semikolon + UTF-8 fehlte!
        {'sep': ',', 'encoding': 'utf-8-sig'},   # Für Excel-Dateien mit BOM
        {'sep': ';', 'encoding': 'utf-8-sig'},   
        {'sep': ';', 'encoding': 'latin1'},      # Fallback für alte Windows-Dateien
        {'sep': ',', 'encoding': 'latin1'},
        {'sep': ';', 'encoding': 'cp1252'},
    ]

    for settings in attempts:
        try:
            df = pd.read_csv(
                filepath, 
                sep=settings['sep'], 
                dtype={'stadtteil_id': str}, 
                encoding=settings['encoding']
            )
            
            # Prüfen, ob das Einlesen sinnvoll war (mindestens 2 Spalten)
            if df.shape[1] > 1:
                df.columns = [c.strip().lower() for c in df.columns]
                # Optional: Debug-Ausgabe, damit du siehst, was geklappt hat
                # print(f"-> Erfolg bei {keyword}: {settings['encoding']} mit '{settings['sep']}'")
                return df
        except:
            continue
            
    print(f"!!! Konnte Datei für '{keyword}' nicht korrekt lesen.")
    return pd.DataFrame()

df_sozial = load_smart_csv("mindest")
df_alter  = load_smart_csv("alter")

# Temperatur-Datei explizit laden
temp_file_path = find_file("temp_stadtteile", ".csv")
if temp_file_path:
    try:
        df_hitze = pd.read_csv(temp_file_path, sep=',', encoding='utf-8')
        if df_hitze.shape[1] <= 1:
            df_hitze = pd.read_csv(temp_file_path, sep=';', encoding='utf-8')
    except:
        try:
            df_hitze = pd.read_csv(temp_file_path, sep=';', encoding='latin1')
        except:
            df_hitze = pd.DataFrame()
    if not df_hitze.empty:
        df_hitze.columns = [c.strip().lower() for c in df_hitze.columns]
else:
    df_hitze = pd.DataFrame()

geo_path  = find_file("stadtteile", ".geojson")

geojson = {}
if geo_path:
    with open(geo_path, "r", encoding="utf-8") as f:
        geojson = json.load(f)
    # --- GEO LOOKUP: ID <-> NAME ---
    geo_lookup = pd.DataFrame([
        {
            "stadtteil_id": str(f["properties"]["id"]).zfill(3),
            "stadtteil_name_geo": f["properties"].get("name")
        }
        for f in geojson["features"]
    ])

if df_sozial.empty or df_alter.empty or df_hitze.empty or not geojson:
    print("!!! FEHLER: Daten fehlen.")
    sys.exit()

# --- HITZE DATEN (Tropennächte) ---
# --- HITZE DATEN MIT ID ANREICHERN ---
df_hitze = pd.merge(
    df_hitze,
    geo_lookup,
    left_on="name",                 # Spalte in Hitze-CSV
    right_on="stadtteil_name_geo",  # Spalte aus GeoJSON
    how="left"
)
df = df_hitze.copy()

# HARTE Kontrolle
print("Spalten df_hitze:", df_hitze.columns.tolist())

if df_hitze["stadtteil_id"].isna().any():
    print(
        "⚠️ Hitze ohne ID:",
        df_hitze[df_hitze["stadtteil_id"].isna()]["name"].unique()
    )

df['date'] = pd.to_datetime(df['date'], errors='coerce')
df['min_temp'] = pd.to_numeric(df['min_temp'], errors='coerce')

df = df.set_index('date')

# Nacht: 18:00 – 06:00
df_night = df.between_time('18:00', '06:00')

# Nacht-Datum korrekt zuordnen
df_night['night_date'] = (
    df_night.index.normalize() -
    pd.to_timedelta((df_night.index.hour < 18).astype(int), unit='D')
)

# Minimum der stündlichen Mitteltemperatur pro Nacht
nightly_min = (
    df_night
    .groupby(['stadtteil_id', 'night_date'])['min_temp']
    .min()
    .reset_index()
)

#SCHWELLWERT ÄNDERN
tropical_counts = (
    nightly_min[nightly_min['min_temp'] >= 14]
    .groupby('stadtteil_id')
    .size()
    .reset_index(name='Tropennächte')
)
tropical_counts = tropical_counts.merge(
    geo_lookup[['stadtteil_id', 'stadtteil_name_geo']],
    on='stadtteil_id',
    how='left'
)

print(tropical_counts[['stadtteil_name_geo', 'Tropennächte']].sort_values('Tropennächte', ascending=False))
# --- ALTER DATEN (Mit separaten Spalten) ---
id_col_alter = next((c for c in df_alter.columns if 'id' in c), 'stadtteil_id')
df_alter['id_clean'] = df_alter[id_col_alter].astype(str).str.zfill(3)

# NEUE NAMEN: Explizite Bereiche statt "Plus"
df_alter['Quote_60_64'] = pd.to_numeric(df_alter['quote_60_bis_u65'].astype(str).str.replace(',','.'), errors='coerce')
df_alter['Quote_65_74'] = pd.to_numeric(df_alter['quote_65_bis_u75'].astype(str).str.replace(',','.'), errors='coerce')
df_alter['Quote_75_84'] = pd.to_numeric(df_alter['quote_75_bis_u85'].astype(str).str.replace(',','.'), errors='coerce')
df_alter['Quote_ab_85'] = pd.to_numeric(df_alter['quote_ab_85'].astype(str).str.replace(',','.'), errors='coerce')

# --- SOZIAL DATEN (Alle Jahre) ---
id_col_sozial = next((c for c in df_sozial.columns if 'id' in c), 'stadtteil_id')
df_sozial['id_clean'] = df_sozial[id_col_sozial].astype(str).str.zfill(3)

# Alle Jahre extrahieren
df_sozial['Quote_2021'] = pd.to_numeric(df_sozial['quote_2021'].astype(str).str.replace(',','.'), errors='coerce')
df_sozial['Quote_2022'] = pd.to_numeric(df_sozial['quote_2022'].astype(str).str.replace(',','.'), errors='coerce')
df_sozial['Quote_2023'] = pd.to_numeric(df_sozial['quote_2023'].astype(str).str.replace(',','.'), errors='coerce')

# --- MERGE ALLES ---
name_col_soz = next((c for c in df_sozial.columns if 'name' in c), 'stadtteil_name')
merged = pd.merge(
    df_sozial,
    # HIER DIE LISTE AKTUALISIEREN:
    df_alter[['id_clean', 'Quote_60_64', 'Quote_65_74', 'Quote_75_84', 'Quote_ab_85']],
    on='id_clean',
    how='left'
)

merged['stadtteil_id'] = merged['id_clean']
df = pd.merge(
    merged,
    tropical_counts,              # enthält stadtteil_id, Tropennächte, stadtteil_name_geo
    on='stadtteil_id',
    how='left'
)



df['Tropennächte'] = df['Tropennächte'].fillna(0).astype(int)

# Dropdown Optionen
dropdown_opts = df.sort_values(name_col_soz)[['stadtteil_id', name_col_soz]].rename(
    columns={'stadtteil_id': 'value', name_col_soz: 'label'}
).to_dict('records')

print(f"--- DATEN BEREIT: {len(df)} Stadtteile ---")


# ==========================================
# 2. VISUALISIERUNGS-FUNKTIONEN
# ==========================================

def create_figure(col, title, colors, selected_id=None):
    sel_id_str = str(selected_id).zfill(3) if selected_id else None
    
    # Deckkraft der Basiskarte
    bg_opacity = 0.9 
    
    # Der Font-Stack, der auch im HTML-Layout genutzt wird
    # Damit sieht die Schrift exakt gleich aus wie bei den Dropdown-Labels
    consistent_font = "Inter, -apple-system, system-ui, sans-serif"

    # --- 1. HAUPTKARTE ERSTELLEN ---
    if col == "Tropennächte":
        # Option 1: Harmonisch & Ausgeglichen
        step_colors = [
            [0/8, "#fffade"], [1/8, "#fffade"],  # 0: Fix (Hell)
            [1/8, "#fdeab2"], [2/8, "#fdeab2"],  # 1: Sandgelb
            [2/8, "#ffcc66"], [3/8, "#ffcc66"],  # 2: Golden
            [3/8, "#fa9f42"], [4/8, "#fa9f42"],  # 3: Helles Orange
            [4/8, "#f06b29"], [5/8, "#f06b29"],  # 4: Sattes Orange-Rot
            [5/8, "#d63821"], [6/8, "#d63821"],  # 5: Rot
            [6/8, "#9e1318"], [7/8, "#9e1318"],  # 6: Dunkelrot (Brücke zum Ende)
            [7/8, "#5c0012"], [8/8, "#5c0012"]   # 7: Fix (Extrem dunkel)
        ]
    
        fig = px.choropleth_mapbox(
            df, 
            geojson=geojson, 
            locations="stadtteil_id", 
            featureidkey="properties.id",
            color=col, 
            color_continuous_scale=step_colors,
            range_color=[0, 8],
            mapbox_style="carto-positron", 
            zoom=9.9,  
            center={"lat": 49.50, "lon": 8.49},
            opacity=bg_opacity,
            hover_name=name_col_soz,
            hover_data={col: ':.0f', 'stadtteil_id': False},
            labels={col: "Anzahl Tropennächte"}
        )
        
        fig.update_coloraxes(
            colorbar=dict(
                tickmode='array',
                tickvals=[0.5, 1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5],
                ticktext=['0', '1', '2', '3', '4', '5', '6', '7'],
                title=dict(text="Anzahl", side='top', font=dict(family=consistent_font)),
                thickness=15,
                len=0.7,
                tickfont=dict(family=consistent_font) # Auch die Zahlen anpassen
            )
        )
    else:
        fig = px.choropleth_mapbox(
            df, 
            geojson=geojson, 
            locations="stadtteil_id", 
            featureidkey="properties.id",
            color=col, 
            color_continuous_scale=colors,
            mapbox_style="carto-positron", 
            zoom=9.9,  
            center={"lat": 49.50, "lon": 8.49},
            opacity=bg_opacity,
            hover_name=name_col_soz,
            hover_data={col: ':.1f', 'stadtteil_id': False},
            labels={col: title}
        )
    
    # --- 2. GLOBALE STRICHSTÄRKE ---
    fig.update_traces(
        marker_line_width=1.0,
        marker_line_color='rgba(80, 80, 80, 0.5)'
    )

    # --- 3. MANUELLES HIGHLIGHT ---
    if sel_id_str:
        sel_row = df[df['stadtteil_id'] == sel_id_str]
        if not sel_row.empty:
            fig.add_trace(go.Choroplethmapbox(
                geojson=geojson,
                locations=[sel_id_str],
                z=[1], 
                featureidkey="properties.id",
                colorscale=[[0, 'rgba(0,0,0,0)'], [1, 'rgba(0,0,0,0)']],
                showscale=False,
                marker_line_color="#000000", 
                marker_line_width=4,         
                marker_opacity=1.0,          
                hoverinfo='skip' 
            ))

    # --- LAYOUT UPDATE MIT KORREKTER SCHRIFTART ---
    fig.update_layout(
        title={
            'text': f'<b>{title}</b>',
            'x': 0.5,
            'xanchor': 'center',
            # Hier nutzen wir jetzt exakt denselben Font-String wie im HTML
            'font': {'size': 16, 'color': '#0f172a', 'family': consistent_font}
        },
        margin={"r": 0, "t": 45, "l": 0, "b": 0},
        height=480,
        clickmode='event', 
        uirevision='constant',
        paper_bgcolor='white',
        # Auch hier für den Rest des Charts den Font setzen
        font={'family': consistent_font, 'color': '#0f172a'}
    )
    
    if col != "Tropennächte":
        fig.update_coloraxes(
            colorbar=dict(
                x=1.02,
                len=0.7,
                thickness=15,
                title=dict(side='right', font=dict(size=11, family=consistent_font)),
                tickfont=dict(size=10, family=consistent_font)
            )
        )
    
    return fig

def create_pcp(selected_id=None, age_group='Quote_65_74', poverty_year='Quote_2023'):
    plot_df = df.copy()
    
    consistent_font = "Inter, -apple-system, system-ui, sans-serif"
    
    if selected_id:
        sel_id_str = str(selected_id).zfill(3)
        plot_df['highlight'] = (plot_df['stadtteil_id'] == sel_id_str).astype(int)
        plot_df = plot_df.sort_values('highlight')
        line_color = plot_df['highlight']
        colorscale = [[0, '#e2e8f0'], [1, '#0ea5e9']]
    else:
        line_color = "#818181"
        colorscale = None

    age_labels = {
        'Quote_60_64': '60-64 Jahre (%)',
        'Quote_65_74': '65-74 Jahre (%)',
        'Quote_75_84': '75-84 Jahre (%)',
        'Quote_ab_85': 'ab 85 Jahre (%)'
    }
    
    poverty_labels = {
        'Quote_2021': 'Mindestsicherung 2021 (%)',
        'Quote_2022': 'Mindestsicherung 2022 (%)',
        'Quote_2023': 'Mindestsicherung 2023 (%)'
    }
    
    fig = go.Figure(go.Parcoords(
        line=dict(color=line_color, colorscale=colorscale, showscale=False),
        labelfont=dict(family=consistent_font, size=12, color='#0f172a'),
        tickfont=dict(family=consistent_font, size=11, color='#334155'),
        rangefont=dict(family=consistent_font, size=10, color='#334155'),
        
        dimensions=[
            dict(
                label='Tropennächte',
                values=plot_df['Tropennächte'],
                range=[plot_df['Tropennächte'].min(), plot_df['Tropennächte'].max()]
            ),
            dict(
                label=age_labels.get(age_group, 'Altersanteil'),
                values=plot_df[age_group],
                range=[plot_df[age_group].min(), plot_df[age_group].max()]
            ),
            dict(
                label=poverty_labels.get(poverty_year, 'Mindestsicherung'),
                values=plot_df[poverty_year],
                range=[plot_df[poverty_year].min(), plot_df[poverty_year].max()]
            )
        ]
    ))
    
    fig.update_layout(
        title={
            'text': '<b>Multivariate Analyse</b>',
            'x': 0.5,
            'xanchor': 'center',
            'y': 0.95, 
            'font': {'size': 16, 'color': '#0f172a', 'family': consistent_font}
        },
        # HIER DIE ÄNDERUNG:
        # "r": 80 -> Mehr Platz rechts für "Mindestsicherung..."
        # "t": 100 -> Genug Platz oben für den Titel
        # "l": 60 -> Etwas mehr Platz links für "Tropennächte"
        # "b": 40 -> Platz unten für die Zahlen
        margin={"r": 80, "t": 100, "l": 60, "b": 40}, 
        height=400, 
        paper_bgcolor='white',
        font={'family': consistent_font, 'size': 11}
    )
    
    return fig


# ==========================================
# 3. DASH APP
# ==========================================

app = Dash(__name__, suppress_callback_exceptions=True)

app.layout = html.Div([
    # Header
    html.Div([
        html.Div([
            html.H1('Vulnerabilitätsanalyse Mannheim', style={
                'margin': '0',
                'color': 'white',
                'fontSize': '28px',
                'fontWeight': '700',
                'letterSpacing': '-0.5px'
            })
        ])
    ], style={
        'background': 'linear-gradient(135deg, #0f172a 0%, #1e293b 100%)',
        'padding': '30px 20px',
        'textAlign': 'center',
        'boxShadow': '0 4px 12px rgba(0,0,0,0.15)'
    }),
    
    # Stadtteil-Suche (zentral über allen Karten)
    html.Div([
        html.Div([
            html.Label('Stadtteil auswählen', style={
                'fontWeight': '600',
                'color': '#0f172a',
                'fontSize': '14px',
                'marginBottom': '8px',
                'display': 'block'
            }),
            dcc.Dropdown(
                id='district-selector',
                options=dropdown_opts,
                placeholder="Suchen oder auswählen...",
                clearable=True,
                style={'fontSize': '15px'}
            )
        ], style={'maxWidth': '500px', 'margin': '0 auto'})
    ], style={
        'maxWidth': '1400px',
        'margin': '25px auto',
        'padding': '0 20px'
    }),
    
    # Karten Grid (3 Spalten) mit Dropdowns direkt über den Karten
    html.Div([
        # Tropennächte (mit Platzhalter für gleiche Höhe)
        html.Div([
            html.Div(style={'height': '63px', 'marginBottom': '10px'}),  # Platzhalter damit alle Karten auf gleicher Höhe sind
            dcc.Graph(
                id='g1',
                #SCHWELLWERT ÄNDERN
                figure=create_figure("Tropennächte", "Anzahl Tropennächte (≥14°C)", "YlOrRd"),
                config={'displayModeBar': False}
            )
        ], style={'flex': '1', 'minWidth': '350px'}),
        
        # Altersquote mit Dropdown direkt darüber
        html.Div([
            html.Div([
                html.Label('Altersgruppe', style={
                    'fontWeight': '600',
                    'color': '#0f172a',
                    'fontSize': '14px',
                    'marginBottom': '8px',
                    'display': 'block'
                }),
                dcc.Dropdown(
                    id='age-selector',
                    options=[
                        {'label': '60–64 Jahre', 'value': 'Quote_60_64'},
                        {'label': '65–74 Jahre', 'value': 'Quote_65_74'},
                        {'label': '75–84 Jahre', 'value': 'Quote_75_84'},
                        {'label': 'ab 85 Jahre', 'value': 'Quote_ab_85'}
                    ],
                    value='Quote_65_74',  # Auch hier den Startwert anpassen
                    clearable=False,
                    style={'fontSize': '15px'}
                )
            ], style={'marginBottom': '10px'}),
            dcc.Graph(
                id='g2',
                # HIER WAR DER FEHLER: "Quote_65+" muss zu "Quote_65_74" geändert werden
                figure=create_figure("Quote_65_74", "Altersanteil 65-74 in %", "Greens"),
                config={'displayModeBar': False}
            )
        ], style={'flex': '1', 'minWidth': '350px'}),
        
        # Mindestsicherung mit Dropdown direkt darüber
        html.Div([
            html.Div([
                html.Label('Bezugszeitraum der Mindestsicherungsleistungen', style={
                    'fontWeight': '600',
                    'color': '#0f172a',
                    'fontSize': '14px',
                    'marginBottom': '8px',
                    'display': 'block'
                }),
                dcc.Dropdown(
                    id='poverty-selector',
                    options=[
                        {'label': '2021', 'value': 'Quote_2021'},
                        {'label': '2022', 'value': 'Quote_2022'},
                        {'label': '2023', 'value': 'Quote_2023'}
                    ],
                    value='Quote_2023',
                    clearable=False,
                    style={'fontSize': '15px'}
                )
            ], style={'marginBottom': '10px'}),
            dcc.Graph(
                id='g3',
                figure=create_figure("Quote_2023", "Mindestsicherungsquote 2023 in %", "Blues"),
                config={'displayModeBar': False}
            )
        ], style={'flex': '1', 'minWidth': '350px'})
    ], style={
        'maxWidth': '1400px',
        'margin': '0 auto 25px auto',
        'padding': '0 20px',
        'display': 'flex',
        'gap': '15px',
        'flexWrap': 'wrap'
    }),
    
    # Parallel Coordinates
    html.Div([
        dcc.Graph(id='g4', figure=create_pcp(), config={'displayModeBar': False})
    ], style={'maxWidth': '1400px', 'margin': '0 auto 30px auto', 'padding': '0 20px'}),
    
    dcc.Store(id='store')
    
], style={
    'fontFamily': 'Inter, -apple-system, system-ui, sans-serif',
    'background': '#f1f5f9',
    'minHeight': '100vh',
    'paddingBottom': '0'
})


# ==========================================
# 4. CALLBACKS
# ==========================================

@app.callback(
    Output('store', 'data'),
    Input('g1', 'clickData'),
    Input('g2', 'clickData'),
    Input('g3', 'clickData'),
    Input('district-selector', 'value'),
    State('store', 'data')
)
def handle_interaction(c1, c2, c3, dropdown_val, current_store):
    trigger = ctx.triggered_id
    
    if trigger == 'district-selector':
        return dropdown_val
    
    if ctx.triggered and ctx.triggered[0]['value']:
        raw_id = ctx.triggered[0]['value']['points'][0]['location']
        clicked = str(raw_id).zfill(3)
        return None if clicked == current_store else clicked
    
    return no_update

@app.callback(
    Output('g1', 'figure'),
    Output('g2', 'figure'),
    Output('g3', 'figure'),
    Output('g4', 'figure'),
    Output('district-selector', 'value'),
    Input('store', 'data'),
    Input('age-selector', 'value'),
    Input('poverty-selector', 'value')
)
def update_view(sel, age_group, poverty_year):
    # Labels für die Jahre
    year_labels = {
        'Quote_2021': '2021',
        'Quote_2022': '2022',
        'Quote_2023': '2023'
    }

    # Titel-Formatierung für das Alter: Unterstriche durch Bindestriche ersetzen
    age_title_part = age_group.replace('Quote_', '').replace('_', '-')
    
    return (
        # SCHWELLWERT ÄNDERN
        create_figure("Tropennächte", "Anzahl Tropennächte (≥14°C)", "YlOrRd", sel),
        # HIER DEN TITEL ANPASSEN:
        create_figure(age_group, f"Altersanteil {age_title_part} in %", "Greens", sel),
        create_figure(poverty_year, f"Mindestsicherungsquote {year_labels.get(poverty_year, '')} in %", "Blues", sel),
        create_pcp(sel, age_group, poverty_year),
        sel
    )

if __name__ == '__main__':
    app.run(debug=True)