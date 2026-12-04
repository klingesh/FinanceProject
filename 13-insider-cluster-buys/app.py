"""Browse published insider cluster observations and their historical study."""
from pathlib import Path
import pandas as pd
import streamlit as st
root=Path(__file__).resolve().parent
st.title("Insider cluster buys")
market=st.radio("Market",["US","IN"],horizontal=True)
path=root/"outputs"/f"radar_{market}.csv"
if path.exists():
    df=pd.read_csv(path)
    minimum=st.number_input("Minimum distinct insiders",min_value=3,value=3)
    if not df.empty:
        st.caption(f"Disclosures through {df.data_through.iloc[0]}")
    subset=df[df.n_insiders>=minimum]
    if "size_tercile" in subset and subset.size_tercile.notna().any():
        chosen=st.multiselect("Historical trading-value tercile",sorted(subset.size_tercile.dropna().unique()))
        if chosen:
            subset=subset[subset.size_tercile.isin(chosen)]
    st.dataframe(subset,hide_index=True)
else:
    st.info("This market's radar has not been generated yet.")
study=root/"outputs"/f"returns_{market}.csv"
if study.exists():
    stats=pd.read_csv(study)
    group=st.selectbox("Event group",list(stats.group.unique()))
    st.dataframe(stats[stats.group==group],hide_index=True)
