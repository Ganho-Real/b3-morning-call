import os
import hmac
import streamlit as st

from morning_call_ai import carregar_config

st.set_page_config(page_title="Morning Call B3 — Escolha a Página", layout="wide", initial_sidebar_state="expanded")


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


# --- Gate de acesso: bloqueia tudo antes da autenticação ---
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

# --- Menu de escolha das duas páginas (com imagem de cada) ---
st.title("Morning Call B3")
st.caption("Escolha a página que deseja abrir:")

c1, c2 = st.columns(2)

with c1:
    st.markdown(
        """
        <div style="border:1px solid #1E293B;border-radius:14px;padding:22px;text-align:center;
            background:#0F172A;height:300px;display:flex;flex-direction:column;
            justify-content:center;align-items:center;">
            <div style="font-size:56px;margin-bottom:14px;">📊</div>
            <div style="font-weight:800;font-size:18px;color:#F8FAFC;">
                Morning Call B3 — Dashboard
            </div>
            <div style="color:#94A3B8;font-size:13px;margin-top:8px;line-height:1.4;">
                Preço ao vivo, ranking de ativos, mapa-múndi e agenda econômica.
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    if st.button("Abrir Dashboard", key="abrir_dashboard", width="stretch"):
        st.switch_page("pages/1_Dashboard_Morning_Call.py")

with c2:
    st.markdown(
        """
        <div style="border:1px solid #1E293B;border-radius:14px;padding:22px;text-align:center;
            background:#0F172A;height:300px;display:flex;flex-direction:column;
            justify-content:center;align-items:center;">
            <div style="font-size:56px;margin-bottom:14px;">💹</div>
            <div style="font-weight:800;font-size:18px;color:#F8FAFC;">
                WIN & WDO — Executivo Dark
            </div>
            <div style="color:#94A3B8;font-size:13px;margin-top:8px;line-height:1.4;">
                KPIs, gráfico de anel, comparativo e alertas de notícias.
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    if st.button("Abrir WIN & WDO", key="abrir_win_wdo", width="stretch"):
        st.switch_page("pages/2_WIN_WDO_Executivo.py")

st.divider()
st.caption(
    "Dica: para usar imagens de verdade nos cards, substitua os blocos de "
    "`st.markdown(..., unsafe_allow_html=True)` acima por `st.image(\"caminho/da/imagem.png\")`."
)
