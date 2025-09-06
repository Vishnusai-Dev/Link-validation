from __future__ import annotations
import pandas as pd
from pathlib import Path
from typing import Union

def read_ids(file_path: Union[str, Path], sheet: Union[int, str, None] = 0) -> pd.DataFrame:
    p = Path(file_path)
    if p.suffix.lower() == ".csv":
        df = pd.read_csv(p)
    else:
        df = pd.read_excel(p, sheet_name=sheet)
    if "id" not in df.columns:
        raise ValueError("Input file must contain a column named 'id'.")
    df["id"] = df["id"].astype(str).str.strip()
    df = df.dropna(subset=["id"])
    return df[["id"]]

def write_results_excel(df_links: pd.DataFrame, out_path: Union[str, Path]) -> None:
    out_path = Path(out_path)
    pivot = (
        df_links.assign(found_num=df_links["found"].astype(int))
        .pivot_table(index="id", columns="source", values="found_num", aggfunc="max", fill_value=0)
        .reset_index()
    )
    pivot.columns = ["id"] + [f"found_{c}" for c in pivot.columns[1:]]

    summary = (
        df_links.groupby("source")["found"]
        .value_counts()
        .unstack(fill_value=0)
        .rename(columns={True: "found", False: "not_found"})
        .reset_index()
    )

    with pd.ExcelWriter(out_path, engine="openpyxl") as xw:
        df_links.to_excel(xw, index=False, sheet_name="links")
        summary.to_excel(xw, index=False, sheet_name="summary")
        pivot.to_excel(xw, index=False, sheet_name="pivot")
