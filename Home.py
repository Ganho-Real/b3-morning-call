"""Ponto de entrada único do Morning Call B3.

Tela de senha sem menu lateral; após o login, navega entre as duas páginas
de conteúdo (Dashboard Morning Call e WIN & WDO) e oferece um botão de
"Sair / Voltar à escolha" que desloga e retorna à tela de senha.
"""
import os
import hmac

import streamlit as st

from morning_call_ai import carregar_config

st.set_page_config(
    page_title="Morning Call B3",
    layout="wide",
    initial_sidebar_state="expanded",
)


def _ler_senha_acesso():
    """Lê a senha de acesso de st.secrets, variável de ambiente ou config.json."""
    try:
        if st.secrets.get("senha_acesso"):
            return st.secrets["senha_acesso"]
    except Exception:
        pass
    senha_env = os.environ.get("SENHA_ACESSO")
    if senha_env:
        return senha_env
    try:
        cfg = carregar_config()
        return cfg.get("senha_acesso", "")
    except Exception:
        return ""


# --- Gate de acesso: tela de senha SEM menu lateral ---
if not st.session_state.get("autenticado", False):
    senha_real = _ler_senha_acesso()
    st.title("Morning Call B3")
    st.caption("Informe a senha de acesso para continuar.")
    if senha_real:
        senha_digitada = st.text_input("Senha de acesso", type="password")
        if st.button("Entrar", key="btn_entrar_home"):
            if hmac.compare_digest(senha_digitada or "", senha_real):
                st.session_state["autenticado"] = True
                st.rerun()
            else:
                st.error("Senha incorreta.")
    else:
        st.error("Acesso negado: nenhuma senha de acesso configurada. Defina SENHA_ACESSO (variável de ambiente, st.secrets ou config.json) para continuar.")
        st.stop()
    st.stop()


# --- Após o login: mecanismo de sair / voltar à escolha de página ---
with st.sidebar:
    if st.button("Sair / Voltar à escolha de página", key="btn_sair_home"):
        st.session_state["autenticado"] = False
        st.rerun()
    st.divider()


# --- Navegação entre as duas páginas de conteúdo ---
pg = st.navigation([
    st.Page("pages/1_Dashboard_Morning_Call.py", title="Morning Call B3 — Dashboard", icon="\U0001f4ca"),
    st.Page("pages/2_WIN_WDO_Executivo.py", title="WIN & WDO — Executivo", icon="\U0001f4b9"),
])
pg.run()
