"""Ponto de entrada alternativo do Morning Call B3.

Tela de senha sem menu lateral; após o login, navega entre as duas páginas
de conteúdo (Dashboard Morning Call e WIN & WDO) e oferece um botão de
"Sair / Voltar à escolha" que desloga e retorna à tela de senha.

O gate é o mesmo de app_web.py (auth_gate.py), para os dois entrypoints
terem comportamento idêntico.
"""
import streamlit as st

from auth_gate import exigir_senha

st.set_page_config(
    page_title="Morning Call B3",
    layout="wide",
    initial_sidebar_state="expanded",
)

# --- Gate de acesso: tela de senha SEM menu lateral ---
exigir_senha()

# --- Navegação entre as duas páginas de conteúdo ---
pg = st.navigation([
    st.Page("pages/1_Dashboard_Morning_Call.py", title="Morning Call B3 — Dashboard", icon="📊"),
    st.Page("pages/2_WIN_WDO_Executivo.py", title="WIN & WDO — Executivo", icon="💹"),
])
pg.run()
