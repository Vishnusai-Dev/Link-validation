import streamlit as st
import pandas as pd
import asyncio
from io import BytesIO

from upc_link_finder.io_utils import read_ids, write_results_excel
from upc_link_finder.searchers import run_scan

st.set_page_config(page_title="UPC/EAN → Product Link Finder (UAE)", layout="wide")

st.title("🔎 UPC/EAN → Product Link Finder (UAE Retailers)")
st.markdown("""
Check a list of IDs (UPC/EAN or other strings) across **Centrepoint UAE**, **Brands For Less UAE**, **Namshi UAE**, and **SHEIN**.
Upload a CSV/XLSX with a column **`id`** and click **Start Scan**.
""")

with st.sidebar:
    st.header("Settings")
    concurrency = st.slider("Concurrency", 1, 12, 6)
    jitter_low = st.number_input("Pause jitter low (seconds)", min_value=0.0, value=0.2, step=0.1)
    jitter_high = st.number_input("Pause jitter high (seconds)", min_value=0.0, value=0.6, step=0.1)
    st.caption("Add small pauses to avoid rate limiting and be polite.")

    st.subheader("Google Fallback (optional)")
    use_google = st.toggle("Enable Google 'site:' fallback", value=False)
    google_key = st.text_input("Google API Key", type="password", disabled=not use_google)
    google_cx = st.text_input("Google CX (Custom Search Engine ID)", disabled=not use_google)
    st.caption("If enabled and keys are provided, failed on-site searches will try a Google site: query.")

uploaded = st.file_uploader("Upload CSV/XLSX with an `id` column", type=["csv","xlsx"])
sample_dl = st.toggle("Use a small sample (first 200 IDs) for a quick test", value=False)

if uploaded:
    suffix = ".csv" if uploaded.name.lower().endswith(".csv") else ".xlsx"
    tmp_path = f"/tmp/input_ids{suffix}"
    with open(tmp_path, "wb") as f:
        f.write(uploaded.read())

    try:
        df = read_ids(tmp_path)
        st.success(f"Loaded {len(df)} IDs.")
        st.dataframe(df.head(20))
    except Exception as e:
        st.error(f"Error reading file: {e}")
        st.stop()

    if st.button("Start Scan", type="primary"):
        ids = df["id"].tolist()
        if sample_dl:
            ids = ids[:200]
        st.info(f"Scanning {len(ids)} IDs.")

        with st.spinner("Scanning..."):
            results = asyncio.run(run_scan(
                ids,
                concurrency=concurrency,
                pause_low=jitter_low,
                pause_high=jitter_high,
                use_google=use_google,
                api_key=google_key or "",
                cx=google_cx or ""
            ))

        out_df = pd.DataFrame(results)

        prio = {"site_search": 1, "google_site": 2}
        out_df["prio"] = out_df["match_type"].map(prio).fillna(9)
        out_df = out_df.sort_values(["id", "source", "prio"]).groupby(["id","source"], as_index=False).first().drop(columns=["prio"])

        st.subheader("Results (links)")
        st.dataframe(out_df.head(100))

        from upc_link_finder.io_utils import write_results_excel
        write_results_excel(out_df, "tmp_out.xlsx")
        with open("tmp_out.xlsx", "rb") as f:
            data = f.read()

        st.download_button(
            label="⬇️ Download results (Excel)",
            data=data,
            file_name="retailer_links.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )

        with st.expander("Summary by retailer (found vs not_found)"):
            summary = (
                out_df.groupby("source")["found"]
                .value_counts()
                .unstack(fill_value=0)
                .rename(columns={True: "found", False: "not_found"})
                .reset_index()
            )
            st.dataframe(summary)
else:
    st.info("Upload a CSV or XLSX to begin.")