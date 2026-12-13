import streamlit as st

st.set_page_config(page_title="Morning Call B3", layout="wide", initial_sidebar_state="expanded")

# --- Navegação entre as duas páginas ---
pg = st.navigation([
    st.Page("pages/1_Dashboard_Morning_Call.py", title="Morning Call B3 — Dashboard", icon="📊"),
    st.Page("pages/2_WIN_WDO_Executivo.py", title="WIN & WDO — Executivo Dark", icon="💹"),
])
pg.run()
