import datetime as dt

import pandas as pd
import plotly.express as px
import psycopg2
import streamlit as st

st.set_page_config(page_title="UTC Earthquake Platform", layout="wide")

MAG_ORDER = ["Minor", "Light", "Moderate", "Strong"]
DEPTH_ORDER = ["Shallow", "Intermediate", "Deep"]


@st.cache_data(ttl=300, show_spinner="Mengambil data...")
def query(sql, params=None):
    cfg = st.secrets["postgres"]
    conn = psycopg2.connect(**cfg, sslmode="require", options="-c timezone=UTC")
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return pd.DataFrame(cur.fetchall(), columns=[c[0] for c in cur.description])
    finally:
        conn.close()


st.title("Time-Windowed Earthquake Dashboard (UTC)")

bounds = query("SELECT min(event_time_utc) lo, max(event_time_utc) hi, count(*) n FROM fact_earthquake").iloc[0]
if bounds["n"] == 0:
    st.warning("Database masih kosong. Jalankan notebook ETL terlebih dahulu.")
    st.stop()

lo = pd.Timestamp(bounds["lo"]).tz_convert("UTC").date()
hi = pd.Timestamp(bounds["hi"]).tz_convert("UTC").date()

# ---------- Filter ----------
sb = st.sidebar
sb.header("Filter")
if sb.button("Muat ulang data"):
    st.cache_data.clear()
    st.rerun()

picked = sb.date_input("Rentang tanggal (UTC)", (lo, hi), min_value=lo, max_value=hi)
if len(picked) != 2:
    st.info("Pilih tanggal awal dan akhir.")
    st.stop()
t_from, t_to = sb.slider("Jam (UTC): mulai pada tanggal awal, selesai pada tanggal akhir",
                         0, 24, (0, 24))

start = dt.datetime.combine(picked[0], dt.time(), dt.timezone.utc) + dt.timedelta(hours=t_from)
end = dt.datetime.combine(picked[1], dt.time(), dt.timezone.utc) + dt.timedelta(hours=t_to)

base = query("SELECT * FROM fact_earthquake WHERE event_time_utc >= %s AND event_time_utc < %s "
             "ORDER BY event_time_utc DESC", (start, end))
if base.empty:
    st.warning("Tidak ada event pada rentang ini.")
    st.stop()


def multi(label, column, order=None):
    present = set(base[column])
    options = [x for x in order if x in present] if order else sorted(present)
    return sb.multiselect(label, options, placeholder="Semua")


countries = multi("Negara / wilayah", "country")
regions = multi("Region / negara bagian", "region")
mag_max = float(max(base["magnitude"].max(), 1))
dep_max = float(max(base["depth_km"].max(), 1))
mag_rng = sb.slider("Magnitudo", 0.0, mag_max, (0.0, mag_max))
dep_rng = sb.slider("Kedalaman (km)", 0.0, dep_max, (0.0, dep_max))
mag_cat = multi("Kategori magnitudo", "mag_category", MAG_ORDER)
dep_cat = multi("Kategori kedalaman", "depth_category", DEPTH_ORDER)
tsunami = sb.selectbox("Flag tsunami", ["Semua", "Ya", "Tidak"])
alerts = multi("Level alert", "alert")
types = multi("Tipe event", "event_type")

mask = base["magnitude"].between(*mag_rng) & base["depth_km"].between(*dep_rng)
for col, chosen in [("country", countries), ("region", regions), ("mag_category", mag_cat),
                    ("depth_category", dep_cat), ("alert", alerts), ("event_type", types)]:
    if chosen:
        mask &= base[col].isin(chosen)
if tsunami != "Semua":
    mask &= base["tsunami"] == (1 if tsunami == "Ya" else 0)
df = base[mask].copy()

# ---------- KPI ----------
k = st.columns(5)
k[0].metric("Event terfilter", f"{len(df):,}")
k[1].metric("Total di database", f"{int(bounds['n']):,}")
k[2].metric("Magnitudo maks", f"{df['magnitude'].max():.1f}" if len(df) else "-")
k[3].metric("Rata-rata kedalaman", f"{df['depth_km'].mean():.1f} km" if len(df) else "-")
k[4].metric("Flag tsunami", int(df["tsunami"].sum()))
if df.empty:
    st.warning("Tidak ada event yang cocok dengan filter.")
    st.stop()

tabs = st.tabs(["Tren", "Distribusi", "Geografi", "Insight", "Data", "Warehouse", "Pipeline"])

with tabs[0]:
    freq = st.radio("Granularitas", ["Harian", "Per jam"], horizontal=True)
    df["waktu"] = df["event_time_utc"].dt.floor("D" if freq == "Harian" else "h")
    trend = df.groupby(["waktu", "mag_category"]).size().reset_index(name="jumlah")
    st.plotly_chart(px.bar(trend, x="waktu", y="jumlah", color="mag_category",
                           category_orders={"mag_category": MAG_ORDER}))

with tabs[1]:
    a, b = st.columns(2)
    a.plotly_chart(px.histogram(df, x="magnitude", nbins=40, title="Distribusi magnitudo"))
    b.plotly_chart(px.histogram(df, x="depth_km", nbins=40, title="Distribusi kedalaman (km)"))
    heat = pd.crosstab(df["mag_category"], df["depth_category"]).reindex(
        index=MAG_ORDER, columns=DEPTH_ORDER, fill_value=0)
    st.plotly_chart(px.imshow(heat, text_auto=True, title="Magnitudo x kedalaman", aspect="auto"))

with tabs[2]:
    top = df["country"].value_counts().head(15).rename_axis("country").reset_index(name="jumlah")
    st.plotly_chart(px.bar(top, x="jumlah", y="country", orientation="h", title="15 wilayah teraktif")
                    .update_yaxes(categoryorder="total ascending"))
    fig = px.scatter_map(df, lat="latitude", lon="longitude", color="depth_category",
                         size=df["magnitude"].clip(lower=0.5), size_max=14, hover_name="place",
                         hover_data=["magnitude", "depth_km", "event_time_utc"],
                         category_orders={"depth_category": DEPTH_ORDER},
                         zoom=0.5, height=600, map_style="open-street-map")
    st.plotly_chart(fig)

with tabs[3]:
    g = df.groupby("depth_category").agg(
        event=("event_id", "count"), tsunami_persen=("tsunami", "mean"),
        rata_significance=("significance", "mean"), rata_magnitudo=("magnitude", "mean"))
    g["tsunami_persen"] *= 100
    st.subheader("Kedalaman vs risiko (mengikuti filter)")
    st.dataframe(g.round(2))
    st.plotly_chart(px.box(df, x="depth_category", y="significance",
                           category_orders={"depth_category": DEPTH_ORDER}))
    st.caption("Korelasi deskriptif, bukan sebab-akibat. Perhatikan jumlah event tiap kelompok.")

with tabs[4]:
    term = st.text_input("Cari lokasi atau ID event")
    view = df.drop(columns=["waktu"])
    if term:
        view = view[view["place"].fillna("").str.contains(term, case=False, regex=False)
                    | view["event_id"].str.contains(term, case=False, regex=False)]
    st.dataframe(view, hide_index=True)
    st.download_button("Unduh CSV", view.to_csv(index=False), "earthquakes.csv", "text/csv")

with tabs[5]:
    st.caption("Tabel agregat siap pakai. Hanya mengikuti rentang tanggal, bukan filter lain.")
    for table in ["summary_magnitude", "summary_depth", "summary_hourly", "summary_country"]:
        st.subheader(table)
        st.dataframe(query(f"SELECT * FROM {table} WHERE event_date_utc BETWEEN %s AND %s "
                           "ORDER BY event_date_utc, 2", (picked[0], picked[1])), hide_index=True)

with tabs[6]:
    st.dataframe(query("SELECT * FROM pipeline_run_audit ORDER BY started_at DESC LIMIT 50"), hide_index=True)
