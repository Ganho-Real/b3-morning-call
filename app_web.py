import os
import hmac
import streamlit as st

from morning_call_ai import carregar_config

st.set_page_config(page_title="Morning Call B3", layout="wide", initial_sidebar_state="expanded")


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


# --- Gate de acesso: bloqueia toda a renderização antes da autenticação ---
if not st.session_state.get("autenticado", False):
    senha_real = _ler_senha_acesso()
    if senha_real:
        st.title("Morning Call B3")
        st.caption("Informe a senha de acesso para continuar.")
        senha_digitada = st.text_input("Senha de acesso", type="password")
        col_entrar, _ = st.columns([1, 5])
        with col_entrar:
            if st.button("Entrar", key="btn_entrar_launcher"):
                if hmac.compare_digest(senha_digitada or "", senha_real):
                    st.session_state["autenticado"] = True
                    st.rerun()
                else:
                    st.error("Senha incorreta.")
    else:
        st.info("Nenhuma senha de acesso configurada. Liberando entrada direta.")
        if st.button("Continuar", key="btn_continuar_sem_senha"):
            st.session_state["autenticado"] = True
            st.rerun()
    st.stop()

# --- Navegação entre as duas páginas (após o login) ---
pg = st.navigation([
    st.Page("pages/1_Dashboard_Morning_Call.py", title="Morning Call B3 — Dashboard", icon="📊"),
    st.Page("pages/2_WIN_WDO_Executivo.py", title="WIN & WDO — Executivo Dark", icon="💹"),
])
pg.run()
