
import streamlit as st
import pandas as pd
import plotly.express as px
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

# ==============================
# KONFIGURASI HALAMAN
# ==============================
st.set_page_config(
    page_title="Earthquake Monitoring",
    page_icon="🌍",
    layout="wide"
)

st.title("🌍 Global Earthquake Monitoring Dashboard")
st.caption(
    "Pipeline: USGS API → PySpark (Google Colab) → "
    "Supabase PostgreSQL → Streamlit Cloud"
)


# ==============================
# KONEKSI SUPABASE
# ==============================
@st.cache_resource
def get_engine():
    cfg = st.secrets["database"]

    connection_url = URL.create(
        drivername="postgresql+psycopg2",
        username=cfg["user"],
        password=cfg["password"],
        host=cfg["host"],
        port=int(cfg["port"]),
        database=cfg["dbname"],
        query={"sslmode": "require"}
    )

    return create_engine(
        connection_url,
        pool_pre_ping=True
    )


# ==============================
# LOAD DATA
# ==============================
@st.cache_data(ttl=60)
def load_data():
    engine = get_engine()

    with engine.connect() as conn:

        df_clean = pd.read_sql(
            text("""
                SELECT *
                FROM public.earthquakes_clean
                ORDER BY event_time DESC
            """),
            conn
        )

        df_summary = pd.read_sql(
            text("""
                SELECT *
                FROM public.earthquakes_summary
                ORDER BY total_events DESC
            """),
            conn
        )

    return df_clean, df_summary


# ==============================
# REFRESH DATA
# ==============================
if st.button("🔄 Refresh Data from Supabase"):
    st.cache_data.clear()

try:
    df_clean, df_summary = load_data()

except Exception as e:
    st.error("Gagal mengambil data dari Supabase!")
    st.exception(e)
    st.stop()


# ==============================
# VALIDASI DATA
# ==============================
if df_clean.empty:
    st.warning("Data earthquake masih kosong.")
    st.stop()

required_columns = [
    "magnitude",
    "place",
    "latitude",
    "longitude",
    "tsunami"
]

missing_columns = [
    col for col in required_columns
    if col not in df_clean.columns
]

if missing_columns:
    st.error(
        f"Kolom berikut tidak ditemukan: {missing_columns}"
    )
    st.stop()


# Pastikan data numerik
df_clean["magnitude"] = pd.to_numeric(
    df_clean["magnitude"],
    errors="coerce"
)

df_clean["latitude"] = pd.to_numeric(
    df_clean["latitude"],
    errors="coerce"
)

df_clean["longitude"] = pd.to_numeric(
    df_clean["longitude"],
    errors="coerce"
)

df_clean["tsunami"] = pd.to_numeric(
    df_clean["tsunami"],
    errors="coerce"
)


# ==============================
# FILTER SIDEBAR
# ==============================
st.sidebar.header("Filter Data")

min_mag = st.sidebar.slider(
    "Minimum Magnitude",
    min_value=0.0,
    max_value=8.0,
    value=2.0,
    step=0.5
)

search_place = st.sidebar.text_input(
    "Search Location (e.g., Alaska, Japan)"
)

filtered = df_clean[
    df_clean["magnitude"] >= min_mag
].copy()

if search_place:
    filtered = filtered[
        filtered["place"].str.contains(
            search_place,
            case=False,
            na=False
        )
    ]


# ==============================
# METRIK KPI
# ==============================
st.subheader("📊 Earthquake Statistics")

c1, c2, c3, c4 = st.columns(4)

c1.metric(
    "Total Events",
    len(filtered)
)

c2.metric(
    "Average Magnitude",
    f"{filtered['magnitude'].mean():.2f}"
    if not filtered.empty else "0.00"
)

c3.metric(
    "Max Magnitude",
    f"{filtered['magnitude'].max():.2f}"
    if not filtered.empty else "0.00"
)

c4.metric(
    "Tsunami Alerts",
    int(filtered["tsunami"].fillna(0).sum())
)


# ==============================
# GRAFIK DAN PETA
# ==============================
col_left, col_right = st.columns([1, 1.3])


# GRAFIK MAGNITUDE
with col_left:

    st.subheader("Events by Magnitude Category")

    if not df_summary.empty:

        summary_columns = [
            "magnitude_category",
            "total_events"
        ]

        if all(
            col in df_summary.columns
            for col in summary_columns
        ):

            fig_bar = px.bar(
                df_summary,
                x="magnitude_category",
                y="total_events",
                color="magnitude_category",
                text="total_events",
                title="Earthquake Magnitude Distribution"
            )

            st.plotly_chart(
                fig_bar,
                use_container_width=True
            )

        else:
            st.warning("Kolom data summary tidak lengkap.")

    else:
        st.warning("Data summary masih kosong.")


# PETA GEMPA
with col_right:

    st.subheader("🌍 Earthquake Epicenter Map")

    map_data = filtered.dropna(
        subset=["latitude", "longitude"]
    ).copy()

    if not map_data.empty:

        st.map(
            map_data.rename(
                columns={
                    "latitude": "lat",
                    "longitude": "lon"
                }
            ),
            latitude="lat",
            longitude="lon"
        )

    else:
        st.warning("Tidak ada koordinat gempa yang tersedia.")


# ==============================
# TABEL DATA
# ==============================
st.subheader("📋 Cleaned Earthquake Records")

st.dataframe(
    filtered,
    use_container_width=True,
    hide_index=True
)

st.success(
    f"Berhasil menampilkan {len(filtered)} data earthquake."
)
