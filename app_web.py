"""Ponto de entrada do deploy (Streamlit Cloud) do Morning Call B3.

Protegido pelo gate de senha compartilhado (auth_gate.py): sem autenticar,
nenhuma página de conteúdo é montada. Requer senha_acesso configurada nos
secrets do Streamlit (ou SENHA_ACESSO no ambiente); sem ela, o acesso é
negado para todo mundo (fail-closed).
"""
import streamlit as st

from auth_gate import exigir_senha

st.set_page_config(page_title="Morning Call B3", layout="wide", initial_sidebar_state="expanded")

# --- Gate de senha: antes de montar qualquer navegação/conteúdo ---
exigir_senha()

# --- Navegação entre as duas páginas ---
pg = st.navigation([
    st.Page("pages/1_Dashboard_Morning_Call.py", title="Morning Call B3 — Dashboard", icon="📊"),
    st.Page("pages/2_WIN_WDO_Executivo.py", title="WIN & WDO — Executivo Dark", icon="💹"),
])
pg.run()
