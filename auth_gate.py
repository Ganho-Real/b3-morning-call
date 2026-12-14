"""Gate de senha compartilhado pelos pontos de entrada do Morning Call B3.

Usado por app_web.py (entrypoint do deploy no Streamlit Cloud) e por
Home.py, para os dois terem exatamente o mesmo comportamento:

- Senha lida de st.secrets ("senha_acesso"), da variável de ambiente
  SENHA_ACESSO ou, em uso local, do config.json.
- Comparação em tempo constante (hmac.compare_digest).
- Fail-closed: sem nenhuma senha configurada, ninguém entra.
- Trava simples contra tentativas repetidas na mesma sessão: a partir do
  3º erro, bloqueio temporário crescente (5s, 10s, 20s, ... até 300s).

Quem chama deve ter executado st.set_page_config() antes (ele só pode ser
chamado uma vez e precisa ser o primeiro comando Streamlit do script).
"""
import hmac
import json
import os
import time
from pathlib import Path

import streamlit as st

_CONFIG_PATH = Path(__file__).resolve().parent / "config.json"

# Erros tolerados antes de começar o bloqueio temporário.
_MAX_ERROS_SEM_BLOQUEIO = 3
_BLOQUEIO_BASE_SEGUNDOS = 5
_BLOQUEIO_MAX_SEGUNDOS = 300


def _ler_senha_acesso():
    """Lê a senha de acesso de st.secrets, variável de ambiente ou config.json."""
    try:
        if st.secrets.get("senha_acesso"):
            return str(st.secrets["senha_acesso"])
    except Exception:
        pass
    senha_env = os.environ.get("SENHA_ACESSO")
    if senha_env:
        return senha_env
    try:
        cfg = json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
        if isinstance(cfg, dict):
            return str(cfg.get("senha_acesso") or "")
    except Exception:
        pass
    return ""


def _segundos_bloqueio_restantes():
    bloqueado_ate = st.session_state.get("senha_bloqueado_ate", 0) or 0
    return max(0, int(bloqueado_ate - time.time() + 0.999))


def _registrar_erro():
    erros = int(st.session_state.get("senha_tentativas_erradas", 0) or 0) + 1
    st.session_state["senha_tentativas_erradas"] = erros
    if erros >= _MAX_ERROS_SEM_BLOQUEIO:
        espera = min(
            _BLOQUEIO_BASE_SEGUNDOS * (2 ** (erros - _MAX_ERROS_SEM_BLOQUEIO)),
            _BLOQUEIO_MAX_SEGUNDOS,
        )
        st.session_state["senha_bloqueado_ate"] = time.time() + espera
        return espera
    return 0


def _ocultar_navegacao():
    """Esconde a sidebar na tela de senha.

    Como o gate para a execução antes do st.navigation() do entrypoint,
    o Streamlit mostra a navegação automática da pasta pages/ (incluindo
    o item "app web", nome do arquivo principal). Na tela de login só a
    senha deve aparecer; após autenticar, este CSS não é renderizado e a
    sidebar volta ao normal.
    """
    st.markdown(
        """
        <style>
        [data-testid="stSidebar"],
        [data-testid="stSidebarCollapsedControl"],
        [data-testid="collapsedControl"] {
            display: none !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def exigir_senha(mostrar_sair=True):
    """Bloqueia a execução até o usuário autenticar; depois, libera.

    Se já estiver autenticado, mostra o botão de sair na sidebar (salvo
    mostrar_sair=False, usado pelas páginas internas para não duplicar o
    botão do entrypoint) e retorna. Caso contrário, renderiza a tela de
    senha e chama st.stop(), ou seja, nada do conteúdo protegido é
    montado antes do login.

    As páginas em pages/ também chamam esta função: sem isso, acessar a
    URL direta da página contornaria o gate do entrypoint.
    """
    if st.session_state.get("autenticado", False):
        if mostrar_sair:
            with st.sidebar:
                if st.button("Sair / Voltar à escolha de página", key="btn_sair_home"):
                    st.session_state["autenticado"] = False
                    st.rerun()
                st.divider()
        return

    _ocultar_navegacao()
    senha_real = _ler_senha_acesso()
    st.title("Morning Call B3")
    st.caption("Informe a senha de acesso para continuar.")

    if not senha_real:
        # Fail-closed: sem senha configurada, o app não abre para ninguém.
        st.error(
            "Acesso negado: nenhuma senha de acesso configurada. "
            "Defina senha_acesso nos secrets do Streamlit (ou SENHA_ACESSO "
            "no ambiente) para continuar."
        )
        st.stop()

    restantes = _segundos_bloqueio_restantes()
    if restantes > 0:
        st.error(
            f"Muitas tentativas incorretas. Aguarde {restantes} "
            f"segundo{'s' if restantes != 1 else ''} e tente novamente."
        )
        st.stop()

    senha_digitada = st.text_input("Senha de acesso", type="password")
    if st.button("Entrar", key="btn_entrar_home"):
        if hmac.compare_digest(
            (senha_digitada or "").encode("utf-8"), senha_real.encode("utf-8")
        ):
            st.session_state["autenticado"] = True
            st.session_state["senha_tentativas_erradas"] = 0
            st.session_state["senha_bloqueado_ate"] = 0
            st.rerun()
        else:
            espera = _registrar_erro()
            if espera:
                st.error(
                    f"Senha incorreta. Novas tentativas bloqueadas por "
                    f"{espera} segundos."
                )
            else:
                st.error("Senha incorreta.")
    st.stop()
