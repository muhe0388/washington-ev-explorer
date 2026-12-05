"""Washington EV Explorer: read-only dashboard over the dbt marts."""
import html
import json
import os
import re
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st
import snowflake.connector
import yaml

ROOT = Path(__file__).resolve().parent
LIME = '#d6fb52'
BLUE = '#8aafe8'
COLORS = {'BEV': LIME, 'PHEV': BLUE}
st.set_page_config(page_title='VOLT / Washington EV Explorer', page_icon='🏎️', layout='wide')
st.markdown('''<style>
@import url('https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@500;600;700;800&family=DM+Sans:wght@400;500;600;700&display=swap');
html,body,[class*="st-"]{font-family:'DM Sans',sans-serif;}
.block-container{max-width:1480px;padding-top:1.4rem;padding-bottom:2rem;}
header[data-testid="stHeader"]{background:transparent;}
[data-testid="stSidebar"]{background:#151a16;border-right:1px solid #30372d;}
h1,h2,h3{font-family:'Barlow Condensed',sans-serif!important;letter-spacing:.02em!important;}
.brand{font-family:'Barlow Condensed',sans-serif;font-weight:800;font-size:36px;letter-spacing:5px;color:#d6fb52;}
.eyebrow{font-size:11px;letter-spacing:2.4px;color:#aeb8a6;text-transform:uppercase;font-weight:600;}
.hero{position:relative;overflow:hidden;border:1px solid #394631;border-radius:18px;padding:30px 32px;background:linear-gradient(110deg,#27331e 0%,#182019 55%,#171e18 100%);margin:15px 0 22px;min-height:218px;}
.hero h1{font-size:66px;line-height:.96;margin:12px 0 16px;padding:0;max-width:650px;font-weight:700;}
.hero p{color:#b9c3b2;font-size:14px;max-width:540px;margin:0;line-height:1.7;}
.hero svg{position:absolute;width:430px;right:25px;bottom:15px;opacity:.88;}
.hero .badge{display:inline-block;border:1px solid #5d7049;color:#d6fb52;border-radius:30px;font-size:10px;letter-spacing:1.7px;padding:5px 10px;}
.metrics-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:16px;}
.metric-card{background:#1a201b;border:1px solid #343d31;border-radius:12px;padding:18px 20px;min-height:118px;margin-bottom:18px;}
.metric-card .label{font-size:10px;letter-spacing:1.6px;color:#a4b09b;text-transform:uppercase;}
.metric-card .value{font-family:'Barlow Condensed',sans-serif;font-size:44px;font-weight:600;line-height:1.2;color:#f0f3eb;}
.metric-card .note{font-size:11px;color:#85927c;margin-top:4px;}
.panel-title{font-family:'Barlow Condensed',sans-serif;font-size:27px;line-height:1.1;color:#f1f3eb;}
.panel-sub{color:#96a18e;font-size:12px;margin:6px 0 12px;}
.footer{border-top:1px solid #30392c;color:#8d9985;font-size:11px;padding-top:18px;margin-top:24px;line-height:1.8;}
div[data-testid="stVerticalBlockBorderWrapper"]{border-radius:14px;}
@media(max-width:1200px){[data-testid="stHorizontalBlock"]{flex-direction:column!important;}[data-testid="stColumn"]{width:100%!important;flex:1 1 100%!important;}}
@media(max-width:1050px){.hero svg{opacity:.15;right:-90px;}.hero h1{font-size:52px;}}
@media(max-width:650px){.hero{padding:22px;}.hero h1{font-size:42px;}.metric-card .value{font-size:34px;}}
</style>''', unsafe_allow_html=True)


@st.cache_data(ttl=600, show_spinner='Connecting to the EV warehouse…')
def fetch_data():
    # Local credentials remain outside the repo. Deployment can use st.secrets.
    try:
        secret_settings = dict(st.secrets['snowflake']) if 'snowflake' in st.secrets else None
    except FileNotFoundError:
        secret_settings = None
    if secret_settings:
        settings = secret_settings
    else:
        path = Path(os.environ.get('DBT_PROFILES_DIR', str(Path.home() / '.dbt'))) / 'profiles.yml'
        profile = yaml.safe_load(path.read_text())['ev_dbt_project']
        p = profile['outputs'][profile['target']]
        settings = {k: p[k] for k in ['account', 'user', 'warehouse', 'role']}
        settings['private_key_file'] = str(Path(p['private_key_path']).expanduser())
        if p.get('private_key_passphrase'):
            settings['private_key_file_pwd'] = p['private_key_passphrase']
    database = os.environ.get('EV_DATABASE', 'DBT_DB')
    schema = os.environ.get('EV_ANALYTICS_SCHEMA', 'ANALYTICS_EV')
    if not all(re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', x) for x in [database, schema]):
        raise ValueError('Invalid database or schema identifier')
    query = f'''
        SELECT m.MAKE, m.MODEL, m.MODEL_YEAR, m.EV_TYPE, l.COUNTY,
               SUM(f.VEHICLE_COUNT) AS VEHICLES,
               MIN(f.EXTRACTED_AT) AS SNAPSHOT_AT
        FROM {database}.{schema}.FCT_EV_REGISTRATIONS f
        JOIN {database}.{schema}.DIM_VEHICLE_MODELS m
          ON f.VEHICLE_MODEL_KEY = m.VEHICLE_MODEL_KEY
        JOIN {database}.{schema}.DIM_LOCATIONS l ON f.LOCATION_KEY = l.LOCATION_KEY
        GROUP BY m.MAKE, m.MODEL, m.MODEL_YEAR, m.EV_TYPE, l.COUNTY
    '''
    with snowflake.connector.connect(**settings) as conn:
        with conn.cursor() as cur:
            cur.execute(query)
            frame = pd.DataFrame(cur.fetchall(), columns=[c[0].lower() for c in cur.description])
    frame['vehicles'] = frame['vehicles'].astype(int)
    frame['model_year'] = frame['model_year'].astype(int)
    frame['powertrain'] = frame['ev_type'].map({
        'Battery Electric Vehicle (BEV)': 'BEV',
        'Plug-in Hybrid Electric Vehicle (PHEV)': 'PHEV'
    })
    return frame


def style_chart(fig, height=360):
    fig.update_layout(height=height, paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)', font=dict(color='#bdc7b6', family='DM Sans'),
        margin=dict(l=0, r=16, t=12, b=0),
        legend=dict(title=None, orientation='h', y=1.14, x=0),
        xaxis=dict(gridcolor='#30382b', zeroline=False, title=None),
        yaxis=dict(gridcolor='#30382b', zeroline=False, title=None))
    return fig


try:
    data = fetch_data()
except Exception as exc:
    st.error('The Snowflake data could not be loaded. Check the local connection configuration and warehouse access.')
    with st.expander('Connection details'):
        st.code(f'{type(exc).__name__}: {exc}')
    st.stop()

if st.session_state.pop('_reset_filters', False):
    for key in ['counties', 'makes', 'power', 'years']:
        st.session_state.pop(key, None)

with st.sidebar:
    st.markdown('<div class="brand">VOLT<span style="color:#f1f3eb"> /</span></div>', unsafe_allow_html=True)
    st.caption('WASHINGTON EV EXPLORER')
    st.divider()
    st.markdown('### Configure your view')
    counties = st.multiselect('County', sorted(data['county'].unique()), placeholder='All Washington counties', key='counties')
    makes = st.multiselect('Brand', sorted(data['make'].unique()), placeholder='All brands', key='makes')
    power = st.segmented_control('Powertrain', ['BEV', 'PHEV'], selection_mode='multi', default=['BEV', 'PHEV'], key='power')
    years = st.slider('Model year', int(data.model_year.min()), int(data.model_year.max()),
                      (int(data.model_year.min()), int(data.model_year.max())), key='years')
    st.caption('Model year is the manufacturer’s model year, not a sale or registration date.')
    if st.button('Reset filters', width='stretch'):
        st.session_state['_reset_filters'] = True
        st.rerun()
    st.divider()
    st.markdown('**BEV** · Battery electric\n\n**PHEV** · Plug-in hybrid')
    st.caption('Source: Washington Department of Licensing. Snapshot data, not live sales.')

mask = data.model_year.between(*years) & data.powertrain.isin(power or [])
if counties:
    mask &= data.county.isin(counties)
if makes:
    mask &= data.make.isin(makes)
filtered = data.loc[mask].copy()
snapshot = pd.to_datetime(data.snapshot_at.min()).strftime('%d %b %Y')
st.markdown(f'<div class="eyebrow">REGISTRATION INTELLIGENCE <span style="float:right">WASHINGTON STATE · SNAPSHOT {snapshot.upper()}</span></div>', unsafe_allow_html=True)
st.markdown('''<div class="hero"><div class="badge">ELECTRIC, IN PERSPECTIVE</div>
<h1>Meet Washington’s<br><span style="color:#d6fb52">electric fleet.</span></h1>
<p>Explore the brands, places and powertrains shaping the state’s registered EV fleet. Choose your view. Find the patterns.</p>
<svg viewBox="0 0 600 210" fill="none" xmlns="http://www.w3.org/2000/svg" aria-label="Stylized electric car silhouette">
<ellipse cx="310" cy="181" rx="260" ry="8" fill="#d6fb52" opacity=".08"/>
<path d="M38 136L62 109L162 92L235 44Q249 34 275 34H368Q390 36 410 56L465 99L535 114Q562 121 568 142L570 162H524M432 164H199M105 163H37L30 149Z" stroke="#d6fb52" stroke-width="3"/>
<path d="M178 92L245 47H278V93ZM291 47H365Q379 47 394 61L434 94H291Z" stroke="#9cae86" stroke-width="2" fill="#d6fb52" fill-opacity=".035"/>
<circle cx="151" cy="153" r="44" fill="#151c16" stroke="#9cae86" stroke-width="3"/><circle cx="151" cy="153" r="27" stroke="#d6fb52" stroke-width="2"/>
<circle cx="478" cy="153" r="44" fill="#151c16" stroke="#9cae86" stroke-width="3"/><circle cx="478" cy="153" r="27" stroke="#d6fb52" stroke-width="2"/>
<path d="M151 128V178M126 153H176M478 128V178M453 153H503M54 119H100M530 123L556 132M212 115H412M303 101V145" stroke="#9cae86" stroke-width="2"/>
</svg></div>''', unsafe_allow_html=True)

total = int(filtered.vehicles.sum())
bev = int(filtered.loc[filtered.powertrain.eq('BEV'), 'vehicles'].sum())
rank = filtered.groupby('make', as_index=False).vehicles.sum().sort_values(['vehicles','make'], ascending=[False,True])
leader = rank.iloc[0]['make'] if total else '—'
share = 100 * int(rank.iloc[0]['vehicles']) / total if total else 0
cards = [ ('Registered vehicles', f'{total:,}', 'IN THE CURRENT SELECTION'),
          ('Battery electric share', f'{100*bev/total:.1f}%' if total else '—', 'BEV / ALL SELECTED EVs'),
          ('Leading brand', html.escape(leader), f'{share:.1f}% OF SELECTED VEHICLES' if total else 'NO MATCHING VEHICLES'),
          ('Counties represented', str(filtered.loc[filtered.county.ne('Unknown'), 'county'].nunique()), 'KNOWN WASHINGTON COUNTIES') ]
card_html = ''.join(f'<div class="metric-card"><div class="label">{label}</div><div class="value">{value}</div><div class="note">{note}</div></div>' for label,value,note in cards)
st.markdown('<div class="metrics-grid">' + card_html + '</div>', unsafe_allow_html=True)

if not total:
    st.info('No vehicles match these filters. Select at least one powertrain or broaden your county, brand or model-year selection.')
    st.stop()

overview, garage, notes = st.tabs(['01 / MARKET OVERVIEW', '02 / MODEL GARAGE', '03 / ABOUT THE DATA'])
with overview:
    left, right = st.columns([1.1,1], gap='large')
    with left:
        st.markdown('<div class="panel-title">Where the fleet lives</div><div class="panel-sub">County registration counts · hover to explore</div>', unsafe_allow_html=True)
        geo = json.loads((ROOT / 'assets/wa_counties.geojson').read_text())
        base = pd.DataFrame([{'county':f['properties']['NAME'], 'fips':f['id']} for f in geo['features']])
        counts = filtered.groupby('county',as_index=False).vehicles.sum()
        bevs = filtered.loc[filtered.powertrain.eq('BEV')].groupby('county').vehicles.sum()
        map_data = base.merge(counts,on='county',how='left').fillna({'vehicles':0})
        map_data['bev_share'] = map_data['county'].map(bevs).fillna(0).div(map_data.vehicles.replace(0,float('nan'))).mul(100)
        fig = px.choropleth_map(map_data,geojson=geo,locations='fips',color='vehicles',
            hover_name='county',hover_data={'fips':False,'vehicles':':,.0f','bev_share':':.1f'},
            labels={'vehicles':'Registered EVs','bev_share':'BEV share (%)'},
            color_continuous_scale=['#253024','#647b38','#d6fb52'], range_color=[0,max(1,map_data.vehicles.max())],
            center={'lat':47.35,'lon':-120.7},zoom=4.8,map_style={'version':8,'sources':{},'layers':[{'id':'background','type':'background','paint':{'background-color':'#101311'}}]})
        fig.update_traces(marker_line_width=.8,marker_line_color='#647052')
        style_chart(fig,365)
        fig.update_layout(coloraxis_colorbar=dict(title=None,len=.6,thickness=8),margin=dict(l=0,r=0,t=0,b=0))
        st.plotly_chart(fig,width='stretch',config={'displayModeBar':False})
        unmapped = int(counts.loc[~counts.county.isin(base.county), 'vehicles'].sum())
        st.caption(f'Counts show fleet size, not adoption rates. Zero means no vehicles in this selection. {unmapped:,} vehicles have no matching county boundary and remain in totals.')
    with right:
        st.markdown('<div class="panel-title">The brands in front</div><div class="panel-sub">Top 10 brands · split by powertrain</div>', unsafe_allow_html=True)
        leaders = rank.head(10)['make'].tolist()
        bars = filtered[filtered.make.isin(leaders)].groupby(['make','powertrain'],as_index=False).vehicles.sum()
        fig = px.bar(bars,x='vehicles',y='make',color='powertrain',orientation='h',
            color_discrete_map=COLORS,category_orders={'make':leaders,'powertrain':['BEV','PHEV']},
            labels={'vehicles':'Registered vehicles','make':'Brand','powertrain':'Powertrain'})
        style_chart(fig,365)
        fig.update_traces(hovertemplate='%{y}: %{x:,} vehicles<extra>%{fullData.name}</extra>')
        st.plotly_chart(fig,width='stretch',config={'displayModeBar':False})
        st.caption('BEV and PHEV together form the total registered EV fleet shown here.')
    st.divider()
    st.markdown('<div class="panel-title">A look across model years</div><div class="panel-sub">The composition of today’s snapshot, by manufacturer model year · not annual sales</div>',unsafe_allow_html=True)
    by_year = filtered.groupby(['model_year','powertrain'],as_index=False).vehicles.sum()
    fig = px.bar(by_year,x='model_year',y='vehicles',color='powertrain',color_discrete_map=COLORS,
        labels={'model_year':'Model year','vehicles':'Registered vehicles','powertrain':'Powertrain'})
    style_chart(fig,260)
    st.plotly_chart(fig,width='stretch',config={'displayModeBar':False})

with garage:
    st.markdown('### Find your place in the fleet')
    st.caption('Compare registration counts and model-year composition, not price, sales or driving range.')
    options = sorted((filtered.make + ' / ' + filtered.model).unique())
    selected = st.multiselect('Compare up to 3 models', options, default=options[:0],max_selections=3)
    garage_data = filtered.assign(vehicle=filtered.make + ' / ' + filtered.model)
    if selected:
        comparison=garage_data[garage_data.vehicle.isin(selected)].groupby(['vehicle','model_year'],as_index=False).vehicles.sum()
        fig=px.bar(comparison,x='model_year',y='vehicles',color='vehicle',barmode='group',color_discrete_sequence=[LIME,BLUE,'#e4af7b'])
        st.plotly_chart(style_chart(fig),width='stretch')
    leaderboard = garage_data.groupby(['make','model','powertrain'],as_index=False).agg(vehicles=('vehicles','sum'),oldest_model_year=('model_year','min'),newest_model_year=('model_year','max')).sort_values('vehicles',ascending=False)
    st.dataframe(leaderboard.rename(columns={'make':'Brand','model':'Model','powertrain':'Type','vehicles':'Registered vehicles','oldest_model_year':'Oldest model year','newest_model_year':'Newest model year'}),hide_index=True,width='stretch')
    st.download_button('Download this model breakdown',leaderboard.to_csv(index=False),'ev_model_breakdown.csv','text/csv')

with notes:
    st.markdown('### Read the road correctly')
    st.markdown('''
**What is counted?** One vehicle per unique DOL vehicle ID in the current API snapshot, with location state `WA`. This is an inventory snapshot, not transaction or sales history.

**How is it built?** Official API → Python → Snowflake raw JSON → dbt staging view → model and location dimensions + vehicle registration fact table → this app.

**What do the filters mean?** County, brand, powertrain and model-year filters apply to every chart and metric, including the model garage. An empty county or brand filter means all; an empty powertrain selection means none.

**What is excluded?** Records located outside Washington State remain in raw storage but are excluded from these marts. This dataset covers BEVs and PHEVs, not the entire vehicle market.

**What should not be inferred?** Counts are not sales or population-adjusted adoption rates. Model year is not registration year. Source range data can be missing or zero-coded and is not used for vehicle recommendations.

**Data freshness.** The app caches read-only Snowflake query results for ten minutes. API extraction and dbt builds run separately; opening the app does not refresh the source snapshot.
''')
    st.link_button('View official dataset','https://data.wa.gov/Transportation/Electric-Vehicle-Population-Data/f6w7-q2d2')
    st.caption('County boundaries: Plotly datasets county GeoJSON, derived from US Census boundaries; Washington subset bundled with the app.')

st.markdown(f'<div class="footer">VOLT / WASHINGTON EV EXPLORER &nbsp; · &nbsp; {snapshot.upper()} API SNAPSHOT<br>Source: Washington State Department of Licensing · Built with Snowflake, dbt & Streamlit · Registered fleet, not sales.</div>',unsafe_allow_html=True)
