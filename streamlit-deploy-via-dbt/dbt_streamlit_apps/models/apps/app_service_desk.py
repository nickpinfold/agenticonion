# ====================DBT_MODEL_STUB====================
# Inert in Streamlit, load-bearing in dbt. dbt reads the dbt.ref() calls below for
# lineage, so `dbt build` builds every mart this app reads before deploying it, and
# dbt.config() for the materialisation and the app settings. Streamlit never calls
# model(), so none of this runs in the app.
#
# app_packages is the single dependency list. The streamlit materialisation writes
# it into requirements.txt and pyproject.toml as given, and into environment.yml
# with == turned into conda's =. Exact pins only: the warehouse runtime's Snowflake
# Anaconda channel rejects ranges such as >=.


def model(dbt, session):
    dbt.config(
        materialized="streamlit",
        meta={
            "app_title": "Service Desk",
            "app_main_file": "app_service_desk.py",
            "app_stage_folder": "app_service_desk",
            "app_packages": [
                # Pinned so every host runs the same Streamlit: 1.52.2 is the newest on
                # Snowflake's warehouse channel, and Databricks Apps otherwise keep their
                # preinstalled 1.38.0, which predates width="stretch".
                "streamlit==1.52.2",
                "pandas==2.3.3",
                "plotly==7.1.0",
                "pydeck==0.9.3",
                "snowflake-snowpark-python",
            ],
        },
    )
    dbt.ref("mart_sla_daily")
    dbt.ref("mart_backlog_daily")
    dbt.ref("mart_agent_monthly")
    dbt.ref("fct_ticket")
    dbt.ref("mart_ticket_location_monthly")
    return None


# ====================IMPORTS====================
import os

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import pydeck as pdk
import streamlit as st

st.set_page_config(layout="wide", page_title="Service Desk")

PRIORITY_COLOURS = {"P1": "#B42318", "P2": "#E07B39", "P3": "#0E7490", "P4": "#94A3B8"}
PRIORITIES = ["P1", "P2", "P3", "P4"]
SEGMENTS = ["Enterprise", "Business", "Starter"]
WELLINGTON_CBD = {"latitude": -41.2865, "longitude": 174.7762}
MAP_STYLE = "https://basemaps.cartocdn.com/gl/voyager-gl-style/style.json"

# ====================SESSION====================
# One source, every host. In Streamlit in Snowflake the app uses its own Snowpark
# session. As a Databricks App (DATABRICKS_APP_NAME is set) it queries the SQL
# warehouse as the app's service principal. On Cloud Run (BQ_DATASET is set) it
# queries BigQuery as the service's runtime service account, or locally as you
# through Application Default Credentials. Against a Fabric Warehouse
# (FABRIC_SQL_ENDPOINT is set) it queries over ODBC as you, signed in with the Azure
# CLI. In the browser, as an stlite bundle hosted as a Fabric App, it reads the
# marts from snapshot files packed beside it (APP_SNAPSHOT_DIR, or WebAssembly).
# The small sessions offer the same methods the app calls: sql(query).to_pandas()
# and the current location.


class DatabricksResult:
    def __init__(self, connection, query):
        self._connection = connection
        self._query = query

    def to_pandas(self):
        with self._connection.cursor() as cursor:
            cursor.execute(self._query)
            return cursor.fetchall_arrow().to_pandas()


class DatabricksSession:
    def __init__(self):
        from databricks import sql
        from databricks.sdk.core import Config

        config = Config()
        self._connection = sql.connect(
            server_hostname=config.host,
            http_path=f"/sql/1.0/warehouses/{os.environ['DATABRICKS_WAREHOUSE_ID']}",
            credentials_provider=lambda: config.authenticate,
        )

    def sql(self, query):
        return DatabricksResult(self._connection, query)

    def get_current_database(self):
        return os.environ.get("APP_CATALOG")

    def get_current_schema(self):
        return os.environ.get("APP_SCHEMA")


@st.cache_resource
def get_databricks_session():
    return DatabricksSession()


class BigQueryResult:
    def __init__(self, client, query, max_bytes_billed):
        self._client = client
        self._query = query
        self._max_bytes_billed = max_bytes_billed

    def to_pandas(self):
        from google.cloud import bigquery

        # Every job carries a byte cap: a query that would bill more fails instead.
        # A cached result bills nothing, so the cap never applies to it;
        # BQ_USE_QUERY_CACHE=false forces a fresh job (used to test the cap).
        job_config = bigquery.QueryJobConfig(
            maximum_bytes_billed=self._max_bytes_billed,
            use_query_cache=os.environ.get("BQ_USE_QUERY_CACHE", "true").lower() != "false",
        )
        job = self._client.query(self._query, job_config=job_config)
        return job.to_dataframe(create_bqstorage_client=False)


class BigQuerySession:
    def __init__(self):
        from google.cloud import bigquery

        self._project = os.environ["PROJECT_ID"]
        self._dataset = os.environ["BQ_DATASET"]
        self._max_bytes_billed = int(os.environ.get("BQ_MAX_BYTES_BILLED", "1000000000"))
        self._client = bigquery.Client(project=self._project, location=os.environ.get("BQ_LOCATION", "US"))

    def sql(self, query):
        return BigQueryResult(self._client, query, self._max_bytes_billed)

    def get_current_database(self):
        return f"`{self._project}`"     # project ids contain hyphens

    def get_current_schema(self):
        return self._dataset


@st.cache_resource
def get_bigquery_session():
    return BigQuerySession()


class FabricResult:
    def __init__(self, connection, query):
        self._connection = connection
        self._query = query

    def to_pandas(self):
        cursor = self._connection.cursor()
        cursor.execute(self._query)
        columns = [c[0] for c in cursor.description]
        return pd.DataFrame.from_records(cursor.fetchall(), columns=columns)


class FabricSession:
    def __init__(self):
        import struct

        import pyodbc
        from azure.identity import AzureCliCredential

        # An Entra access token from the Azure CLI sign-in, passed to the driver as
        # SQL_COPT_SS_ACCESS_TOKEN (1256). Nothing is stored or printed.
        token = AzureCliCredential().get_token("https://database.windows.net/.default").token
        raw = token.encode("utf-16-le")
        self._warehouse = os.environ.get("FABRIC_WAREHOUSE", "poc_wh")
        self._schema = os.environ.get("FABRIC_SCHEMA", "dp")
        self._connection = pyodbc.connect(
            "Driver={ODBC Driver 18 for SQL Server};"
            f"Server={os.environ['FABRIC_SQL_ENDPOINT']},1433;Database={self._warehouse};Encrypt=yes;",
            attrs_before={1256: struct.pack(f"<I{len(raw)}s", len(raw), raw)},
        )

    def sql(self, query):
        return FabricResult(self._connection, query)

    def get_current_database(self):
        return self._warehouse

    def get_current_schema(self):
        return self._schema


@st.cache_resource
def get_fabric_session():
    return FabricSession()


class SnapshotSession:
    """Marts exported to files beside the app: no database, no credentials. Used
    in the browser (stlite on Pyodide), where no database driver exists."""

    def __init__(self, folder):
        self._folder = folder

    def read_table(self, table_name):
        import json

        manifest = json.load(open(f"{self._folder}/_manifest.json"))
        entry = manifest["marts"][table_name]
        path = f"{self._folder}/{entry['file']}"
        frame = pd.read_parquet(path) if path.endswith(".parquet") else pd.read_csv(path)
        for col in entry.get("dates", []):
            frame[col] = pd.to_datetime(frame[col])
        return frame

    def get_current_database(self):
        return "snapshot"

    def get_current_schema(self):
        return self._folder


def in_browser():
    import sys

    return sys.platform == "emscripten"


if os.environ.get("DATABRICKS_APP_NAME"):
    session = get_databricks_session()
elif os.environ.get("BQ_DATASET"):
    session = get_bigquery_session()
elif os.environ.get("FABRIC_SQL_ENDPOINT"):
    session = get_fabric_session()
elif os.environ.get("APP_SNAPSHOT_DIR") or in_browser():
    session = SnapshotSession(os.environ.get("APP_SNAPSHOT_DIR", "data"))
else:
    conn = st.connection("snowflake")
    session = conn.session()


def get_app_schema():
    """Database and schema the app is deployed into. dbt deploys the app beside
    the marts it reads, so the app's own location is where the data is."""
    try:
        db_name = session.get_current_database()
        schema_name = session.get_current_schema()
    except Exception:
        return None
    if db_name and schema_name:
        return f"{db_name}.{schema_name}"
    return None


df_db_schema = get_app_schema()


# ====================DATA====================
def read_table(table_name):
    # Lower case: BigQuery table names are case-sensitive and dbt creates them in
    # lower case; Snowflake, Databricks and DuckDB do not mind.
    if isinstance(session, SnapshotSession):
        frame = session.read_table(table_name.lower())
    else:
        frame = session.sql(f"select * from {df_db_schema}.{table_name.lower()}").to_pandas()
    frame.columns = [c.upper() for c in frame.columns]
    # Databricks returns timestamps as UTC-aware; Snowflake and DuckDB as naive. The
    # marts hold naive New Zealand local times, so drop the zone, keeping the clock time.
    for col in frame.columns:
        if isinstance(frame[col].dtype, pd.DatetimeTZDtype):
            frame[col] = frame[col].dt.tz_localize(None)
    return frame


@st.cache_data(ttl=600)
def get_sla_daily(df_db_schema):
    frame = read_table("MART_SLA_DAILY")
    for col in ("CREATED_DATE", "WEEK_START", "MONTH_START"):
        frame[col] = pd.to_datetime(frame[col])
    return frame


@st.cache_data(ttl=600)
def get_backlog_daily(df_db_schema):
    frame = read_table("MART_BACKLOG_DAILY")
    frame["CALENDAR_DATE"] = pd.to_datetime(frame["CALENDAR_DATE"])
    return frame


@st.cache_data(ttl=600)
def get_agent_monthly(df_db_schema):
    frame = read_table("MART_AGENT_MONTHLY")
    frame["RESOLVED_MONTH"] = pd.to_datetime(frame["RESOLVED_MONTH"])
    return frame


@st.cache_data(ttl=600)
def get_tickets(df_db_schema):
    frame = read_table("FCT_TICKET")
    frame["CREATED_DATE"] = pd.to_datetime(frame["CREATED_DATE"])
    return frame


@st.cache_data(ttl=600)
def get_ticket_locations(df_db_schema):
    frame = read_table("MART_TICKET_LOCATION_MONTHLY")
    frame["MONTH_START"] = pd.to_datetime(frame["MONTH_START"])
    return frame


# ====================SIDEBAR====================
def render_sidebar(sla_df):
    st.sidebar.title("🎫 Service Desk")
    st.sidebar.header("Filters")

    first_day = sla_df["CREATED_DATE"].min().date()
    last_day = sla_df["CREATED_DATE"].max().date()
    picked = st.sidebar.date_input(
        "Raised between",
        value=(first_day, last_day),
        min_value=first_day,
        max_value=last_day,
        help="Applies to every tab: tickets raised, days in the backlog, months resolved.",
    )
    start, end = (picked if isinstance(picked, (list, tuple)) and len(picked) == 2 else (first_day, last_day))

    priorities = st.sidebar.multiselect("Priority", PRIORITIES, default=PRIORITIES)
    segments = st.sidebar.multiselect("Customer segment", SEGMENTS, default=SEGMENTS)

    st.sidebar.markdown("---")
    st.sidebar.info(
        "ℹ️ Kōwhai Cloud is fictional and every ticket is synthetic. "
        "The New Zealand public holidays are real. Built and deployed by dbt."
    )
    return pd.Timestamp(start), pd.Timestamp(end), priorities, segments


# ====================TABS====================
def render_main_tabs(filters, sla_df, backlog_df, agent_df, tickets_df, locations_df):
    tab_sla, tab_backlog, tab_agents, tab_open, tab_map, tab_about = st.tabs(
        ["📈 SLA", "📦 Backlog", "🧑‍💼 Agents", "🎫 Open tickets", "🗺️ Map", "ℹ️ About the data"]
    )
    with tab_sla:
        render_tab_sla(filter_sla(sla_df, filters))
    with tab_backlog:
        render_tab_backlog(filter_backlog(backlog_df, filters))
    with tab_agents:
        render_tab_agents(filter_agents(agent_df, filters))
    with tab_open:
        render_tab_open(filter_tickets(tickets_df, filters))
    with tab_map:
        render_tab_map(filter_locations(locations_df, filters))
    with tab_about:
        render_tab_about()


def render_tab_sla(sla_df):
    st.header("Service levels")
    if sla_df.empty:
        st.warning("No tickets match the filters")
        return

    totals = sla_df[["TICKETS", "RESPONSE_MET", "RESPONSE_BREACHED", "RESOLUTION_MET",
                     "RESOLUTION_BREACHED", "CSAT_RESPONSES", "CSAT_SCORE_TOTAL"]].sum()
    col_tickets, col_response, col_resolution, col_csat = st.columns(4)
    col_tickets.metric("Tickets raised", f"{int(totals['TICKETS']):,}")
    col_response.metric("First response in SLA", pct(totals["RESPONSE_MET"], totals["RESPONSE_MET"] + totals["RESPONSE_BREACHED"]))
    col_resolution.metric("Resolved in SLA", pct(totals["RESOLUTION_MET"], totals["RESOLUTION_MET"] + totals["RESOLUTION_BREACHED"]))
    col_csat.metric("Satisfaction (1-5)", f"{totals['CSAT_SCORE_TOTAL'] / totals['CSAT_RESPONSES']:.2f}"
                    if totals["CSAT_RESPONSES"] else "-")

    render_sla_trend_chart(sla_df)
    st.caption("The last few weeks read high: a ticket counts once it is done or already late, "
               "so recent tickets still inside their target are not in the share yet.")
    render_breaches_by_priority_chart(sla_df)


def render_tab_backlog(backlog_df):
    st.header("Flow and backlog")
    if backlog_df.empty:
        st.warning("No days match the filters")
        return
    st.caption("Open tickets at the end of each day, including those waiting on the customer. "
               "Dotted lines mark New Zealand public holidays.")
    render_backlog_chart(backlog_df)
    render_flow_chart(backlog_df)


def render_tab_agents(agent_df):
    st.header("Agents")
    if agent_df.empty:
        st.warning("No resolved tickets match the filters")
        return
    by_agent = (
        agent_df.groupby(["AGENT_NAME", "TEAM"], as_index=False)[
            ["TICKETS_RESOLVED", "RESOLUTION_MET", "REOPENED_TICKETS", "CSAT_RESPONSES", "CSAT_SCORE_TOTAL"]
        ].sum()
    )
    by_agent["RESOLVED_IN_SLA"] = by_agent["RESOLUTION_MET"] / by_agent["TICKETS_RESOLVED"]
    by_agent["REOPEN_RATE"] = by_agent["REOPENED_TICKETS"] / by_agent["TICKETS_RESOLVED"]
    by_agent["SATISFACTION"] = by_agent["CSAT_SCORE_TOTAL"] / by_agent["CSAT_RESPONSES"].where(by_agent["CSAT_RESPONSES"] > 0)
    by_agent = by_agent.sort_values("TICKETS_RESOLVED", ascending=False)

    render_agent_chart(by_agent)
    st.dataframe(
        by_agent[["AGENT_NAME", "TEAM", "TICKETS_RESOLVED", "RESOLVED_IN_SLA", "REOPEN_RATE", "SATISFACTION"]],
        width="stretch",
        hide_index=True,
        column_config={
            "AGENT_NAME": "Agent",
            "TEAM": "Team",
            "TICKETS_RESOLVED": st.column_config.NumberColumn("Resolved", format="%d"),
            "RESOLVED_IN_SLA": st.column_config.ProgressColumn("Resolved in SLA", format="percent", min_value=0, max_value=1),
            "REOPEN_RATE": st.column_config.NumberColumn("Reopened", format="percent"),
            "SATISFACTION": st.column_config.NumberColumn("Satisfaction", format="%.2f"),
        },
    )
    render_download_csv_dataframe(by_agent, "Agent Summary", "service_desk_agents.csv")


def render_tab_open(tickets_df):
    st.header("Open tickets")
    open_df = tickets_df[~tickets_df["IS_RESOLVED"].astype(bool)].copy()
    if open_df.empty:
        st.info("No open tickets match the filters")
        return
    open_df["SLA_STATE"] = open_df.apply(sla_state, axis=1)
    open_df = open_df.sort_values(["PRIORITY", "OPEN_AGE_DAYS"], ascending=[True, False])

    col_open, col_breached, col_waiting = st.columns(3)
    col_open.metric("Open", f"{len(open_df):,}")
    col_breached.metric("Already past an SLA", f"{(open_df['SLA_STATE'] != 'Within SLA').sum():,}")
    col_waiting.metric("Waiting on the customer", f"{(open_df['CURRENT_STATUS'] == 'pending_customer').sum():,}")

    shown = open_df[["TICKET_ID", "PRIORITY", "CURRENT_STATUS", "SLA_STATE", "OPEN_AGE_DAYS", "CATEGORY",
                     "CHANNEL", "CUSTOMER_SEGMENT", "CREATED_AT"]]
    st.dataframe(
        shown,
        width="stretch",
        hide_index=True,
        column_config={
            "TICKET_ID": "Ticket",
            "PRIORITY": "Priority",
            "CURRENT_STATUS": "Status",
            "SLA_STATE": "SLA",
            "OPEN_AGE_DAYS": st.column_config.NumberColumn("Age (days)", format="%d"),
            "CATEGORY": "Category",
            "CHANNEL": "Channel",
            "CUSTOMER_SEGMENT": "Segment",
            "CREATED_AT": st.column_config.DatetimeColumn("Raised", format="D MMM YYYY, HH:mm"),
        },
    )
    render_download_csv_dataframe(shown, "Open Tickets", "service_desk_open_tickets.csv")


def render_tab_map(locations_df):
    st.header("Where tickets come from")
    if locations_df.empty:
        st.warning("No tickets match the filters")
        return
    col_res, col_measure = st.columns(2)
    resolution = col_res.select_slider("Hexagon size (H3 resolution)", options=[8, 9, 10], value=9,
                                       help="8 is about 0.7 km² a cell, 9 about 0.1 km², 10 about 0.015 km².")
    measure = col_measure.radio("Colour by", list(MAP_MEASURES), horizontal=True)

    cells = summarise_cells(locations_df, resolution)
    col_tickets, col_cells, col_busiest = st.columns(3)
    col_tickets.metric("Tickets mapped", f"{int(cells['TICKETS'].sum()):,}")
    col_cells.metric("Hexagons", f"{len(cells):,}")
    col_busiest.metric("Busiest hexagon", f"{int(cells['TICKETS'].max()):,} tickets")

    render_h3_map(cells, MAP_MEASURES[measure], measure)
    st.caption("Each ticket carries the Wellington site it was raised from. The sites are synthetic: "
               "points drawn around suburb centres, not real addresses. Cells are H3 hexagons, "
               "pre-computed in the RAW layer so no warehouse needs an H3 function.")


def render_tab_about():
    st.header("About the data")
    st.markdown(
        """
**Kōwhai Cloud is a fictional software company, and every customer, agent, ticket and survey
answer is synthetic.** No record represents a real person, organisation or call. Categories and
subjects are codes; there is no free text.

**One thing is real: New Zealand's national public holidays**, with Mondayisation. They shape the
flow: demand drops on the day and catches up the day after, and the business-hours SLA clock
does not run on them.

**Locations are synthetic too.** Each ticket carries a Wellington site, drawn around the centre
of a suburb with a small jitter: valid points on the map, not real addresses.

**Service levels**

| Priority | Clock | First response | Resolution |
|---|---|---|---|
| P1 | 24x7 | 30 minutes | 4 hours |
| P2 | Business hours | 2 hours | 2 business days |
| P3 | Business hours | 8 hours | 5 business days |
| P4 | Business hours | 20 hours | 10 business days |

Business hours are 08:00 to 18:00 on weekdays that are not public holidays. Time spent waiting on
the customer does not count towards resolution.

**How it is built.** One `dbt build` runs every layer, then deploys this app:

`RAW seeds → staging → intermediate → marts → this app`

The app is a dbt model. dbt saves its source into a deploy table. On Snowflake it then calls a
procedure, which stages the files and creates the app. On Databricks, Google Cloud and Microsoft
Fabric, where an app cannot be created from SQL, a deployer script reads the queued row and
publishes it: as a Databricks App, as a private Cloud Run service reading BigQuery, or as a
Fabric App that runs this same source in the browser with stlite, on a snapshot of the marts.
"""
    )


# ====================VISUALISATION====================
def render_sla_trend_chart(sla_df):
    weekly = sla_df.groupby("WEEK_START", as_index=False)[
        ["RESPONSE_MET", "RESPONSE_BREACHED", "RESOLUTION_MET", "RESOLUTION_BREACHED"]
    ].sum()
    weekly["First response"] = weekly["RESPONSE_MET"] / (weekly["RESPONSE_MET"] + weekly["RESPONSE_BREACHED"])
    weekly["Resolution"] = weekly["RESOLUTION_MET"] / (weekly["RESOLUTION_MET"] + weekly["RESOLUTION_BREACHED"])
    long = weekly.melt(id_vars="WEEK_START", value_vars=["First response", "Resolution"],
                       var_name="Measure", value_name="In SLA")
    fig = px.line(long, x="WEEK_START", y="In SLA", color="Measure",
                  color_discrete_map={"First response": "#0E7490", "Resolution": "#E07B39"},
                  labels={"WEEK_START": "Week raised"}, title="Share of tickets in SLA, by week raised")
    fig.update_yaxes(tickformat=".0%", range=[0, 1])
    st.plotly_chart(fig, width="stretch")


def render_breaches_by_priority_chart(sla_df):
    by_priority = sla_df.groupby("PRIORITY", as_index=False)[["RESPONSE_BREACHED", "RESOLUTION_BREACHED"]].sum()
    long = by_priority.melt(id_vars="PRIORITY", var_name="Breach", value_name="Tickets")
    long["Breach"] = long["Breach"].map({"RESPONSE_BREACHED": "First response late",
                                         "RESOLUTION_BREACHED": "Resolution late"})
    fig = px.bar(long, x="PRIORITY", y="Tickets", color="Breach", barmode="group",
                 color_discrete_map={"First response late": "#0E7490", "Resolution late": "#E07B39"},
                 category_orders={"PRIORITY": PRIORITIES}, labels={"PRIORITY": "Priority"},
                 title="SLA breaches by priority")
    st.plotly_chart(fig, width="stretch")


def render_backlog_chart(backlog_df):
    fig = px.area(backlog_df, x="CALENDAR_DATE", y="OPEN_TICKETS", color="PRIORITY",
                  color_discrete_map=PRIORITY_COLOURS, category_orders={"PRIORITY": PRIORITIES},
                  labels={"CALENDAR_DATE": "Day", "OPEN_TICKETS": "Open tickets", "PRIORITY": "Priority"},
                  title="Open tickets at the end of each day")
    holidays = backlog_df.loc[backlog_df["IS_PUBLIC_HOLIDAY"].astype(bool), ["CALENDAR_DATE", "HOLIDAY_NAME"]].drop_duplicates()
    for _, row in holidays.iterrows():
        fig.add_vline(x=row["CALENDAR_DATE"], line_dash="dot", line_color="#64748B", opacity=0.6)
    st.plotly_chart(fig, width="stretch")


def render_flow_chart(backlog_df):
    weekly = (
        backlog_df.assign(WEEK=backlog_df["CALENDAR_DATE"].dt.to_period("W-SUN").dt.start_time)
        .groupby("WEEK", as_index=False)[["RAISED", "RESOLVED"]].sum()
    )
    fig = go.Figure()
    fig.add_bar(x=weekly["WEEK"], y=weekly["RAISED"], name="Raised", marker_color="#0E7490")
    fig.add_bar(x=weekly["WEEK"], y=weekly["RESOLVED"], name="Resolved", marker_color="#94A3B8")
    fig.update_layout(barmode="group", title="Tickets raised and resolved, by week",
                      xaxis_title="Week", yaxis_title="Tickets")
    st.plotly_chart(fig, width="stretch")


def render_agent_chart(by_agent):
    top = by_agent.head(15).sort_values("TICKETS_RESOLVED")
    fig = px.bar(top, x="TICKETS_RESOLVED", y="AGENT_NAME", color="TEAM", orientation="h",
                 color_discrete_sequence=["#0E7490", "#E07B39", "#94A3B8"],
                 labels={"TICKETS_RESOLVED": "Tickets resolved", "AGENT_NAME": "", "TEAM": "Team"},
                 title="Tickets resolved, top 15 agents")
    st.plotly_chart(fig, width="stretch")


def render_h3_map(cells, measure_column, measure_label):
    """H3 hexagons coloured red (most) to yellow (least), on a CartoDB basemap."""
    values = cells[measure_column].astype(float)
    low, high = values.min(), values.max()
    share = (values - low) / (high - low) if high > low else values * 0.0
    cells = cells.assign(
        COLOR=[[255, int(220 * (1 - s)), 0, 190] for s in share],
        MEASURE_LABEL=measure_label,
    )
    layer = pdk.Layer(
        "H3HexagonLayer",
        cells,
        get_hexagon="H3_INDEX",
        get_fill_color="COLOR",
        get_line_color=[255, 255, 255, 80],
        line_width_min_pixels=1,
        pickable=True,
        stroked=True,
        filled=True,
        extruded=False,
    )
    view_state = pdk.ViewState(latitude=WELLINGTON_CBD["latitude"], longitude=WELLINGTON_CBD["longitude"],
                               zoom=11.2, pitch=0, bearing=0)
    tooltip = {
        "html": "<b>{TICKETS}</b> tickets<br/>Open at extract: {OPEN_AT_EXTRACT}<br/>"
                "Resolution late: {RESOLUTION_BREACHED}<br/>Mean resolution: {MEAN_RESOLUTION_HOURS} h",
        "style": {"backgroundColor": "#0F172A", "color": "white"},
    }
    st.pydeck_chart(pdk.Deck(layers=[layer], initial_view_state=view_state, tooltip=tooltip,
                             map_style=MAP_STYLE), height=560)


# ====================STATIC_METHODS====================
MAP_MEASURES = {
    "Tickets": "TICKETS",
    "Open at extract": "OPEN_AT_EXTRACT",
    "Resolution late": "RESOLUTION_BREACHED",
}


def summarise_cells(locations_df, resolution):
    """Roll the filtered mart up to one row per hexagon, as plain Python numbers
    so pydeck can serialise them on every host."""
    cells = (
        locations_df[locations_df["H3_RESOLUTION"].astype(int) == resolution]
        .groupby("H3_INDEX", as_index=False)[
            ["TICKETS", "OPEN_AT_EXTRACT", "RESOLUTION_BREACHED", "RESOLVED", "RESOLUTION_MINUTES_RESOLVED"]
        ].sum()
    )
    for col in ("TICKETS", "OPEN_AT_EXTRACT", "RESOLUTION_BREACHED", "RESOLVED"):
        cells[col] = cells[col].astype("int64")
    resolved = cells["RESOLVED"].astype(float)
    minutes = cells["RESOLUTION_MINUTES_RESOLVED"].astype(float)
    cells["MEAN_RESOLUTION_HOURS"] = (minutes / resolved.where(resolved > 0) / 60).round(1).fillna(0.0)
    cells["H3_INDEX"] = cells["H3_INDEX"].astype(str)
    return cells.drop(columns=["RESOLUTION_MINUTES_RESOLVED"])


def pct(numerator, denominator):
    return f"{numerator / denominator:.1%}" if denominator else "-"


def is_breached(value):
    """SLA columns are true, false or null (not yet due); only false is a breach."""
    return not pd.isna(value) and not bool(value)


def sla_state(row):
    if is_breached(row["RESPONSE_SLA_MET"]):
        return "First response late"
    if is_breached(row["RESOLUTION_SLA_MET"]):
        return "Resolution late"
    return "Within SLA"


def filter_sla(sla_df, filters):
    start, end, priorities, segments = filters
    return sla_df[sla_df["CREATED_DATE"].between(start, end)
                  & sla_df["PRIORITY"].isin(priorities)
                  & sla_df["CUSTOMER_SEGMENT"].isin(segments)]


def filter_backlog(backlog_df, filters):
    start, end, priorities, _ = filters
    return backlog_df[backlog_df["CALENDAR_DATE"].between(start, end) & backlog_df["PRIORITY"].isin(priorities)]


def filter_agents(agent_df, filters):
    start, end, _, _ = filters
    return agent_df[agent_df["RESOLVED_MONTH"].between(start.to_period("M").start_time, end)]


def filter_tickets(tickets_df, filters):
    start, end, priorities, segments = filters
    return tickets_df[tickets_df["CREATED_DATE"].between(start, end)
                      & tickets_df["PRIORITY"].isin(priorities)
                      & tickets_df["CUSTOMER_SEGMENT"].isin(segments)]


def filter_locations(locations_df, filters):
    start, end, priorities, segments = filters
    return locations_df[locations_df["MONTH_START"].between(start.to_period("M").start_time, end)
                        & locations_df["PRIORITY"].isin(priorities)
                        & locations_df["CUSTOMER_SEGMENT"].isin(segments)]


def render_download_csv_dataframe(download_dataframe, download_label, download_file_name):
    """Download CSV button for dataframes"""
    st.markdown("---")
    if not download_dataframe.empty:
        st.download_button(
            label="📥 Download " + download_label,
            data=download_dataframe.to_csv(index=False),
            file_name=download_file_name,
            mime="text/csv",
            key=f"download_{download_file_name}",
        )
    else:
        st.info("No data available to download")


# ====================MAIN====================
if __name__ == "__main__":
    st.title("Service Desk")
    st.caption("Service levels, backlog and agent workload for the fictional Kōwhai Cloud. "
               "Synthetic tickets on the real New Zealand holiday calendar, built and deployed by dbt.")
    try:
        sla_df = get_sla_daily(df_db_schema)
        backlog_df = get_backlog_daily(df_db_schema)
        agent_df = get_agent_monthly(df_db_schema)
        tickets_df = get_tickets(df_db_schema)
        locations_df = get_ticket_locations(df_db_schema)
    except Exception as e:
        if "bytesBilledLimitExceeded" in str(e):
            st.error("A query was stopped by the BigQuery byte cap before it could be billed.")
            st.info(f"The cap is {os.environ.get('BQ_MAX_BYTES_BILLED', '1000000000')} bytes a query. "
                    "Fix the query or the mart rather than raising the cap.")
        else:
            st.error(f"Error loading data: {str(e)}")
            st.info(f"Check that the marts exist in {df_db_schema} and the app owner can read them.")
        st.stop()

    filters = render_sidebar(sla_df)
    render_main_tabs(filters, sla_df, backlog_df, agent_df, tickets_df, locations_df)
