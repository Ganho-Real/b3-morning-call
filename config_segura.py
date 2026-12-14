"""Persistência segura de configuração (sem segredos em disco).

Regra única do projeto: segredo nunca é gravado em arquivo. Chaves de API,
senhas e tokens vivem apenas em st.secrets (Streamlit Cloud) ou em variáveis
de ambiente — nunca no config.json.

Este módulo é propositalmente leve (só biblioteca padrão) para poder ser
importado tanto pelo app web quanto pelo terminal local (iniciar.py) e
testado isoladamente.
"""
import json
from pathlib import Path

# Qualquer chave de configuração cujo nome contenha um destes marcadores
# (case-insensitive) é tratada como segredo e removida antes de gravar.
# Cobre, entre outras: gemini_api_key, GEMINI_API_KEY, senha_acesso,
# api_token, client_secret, password.
_MARCADORES_SEGREDO = ("key", "token", "secret", "senha", "password")


def eh_chave_secreta(nome):
    """True se o nome da chave indica segredo e não pode ir para o disco."""
    nome_lower = str(nome).lower()
    return any(marcador in nome_lower for marcador in _MARCADORES_SEGREDO)


def sanitizar_config(config):
    """Cópia da configuração sem nenhuma chave secreta (recursivo).

    Não altera o dict original. Valores que não são dict são mantidos
    como estão; dicts aninhados também são sanitizados.
    """
    if not isinstance(config, dict):
        return {}
    limpa = {}
    for chave, valor in config.items():
        if eh_chave_secreta(chave):
            continue
        if isinstance(valor, dict):
            valor = sanitizar_config(valor)
        limpa[chave] = valor
    return limpa


def _ler_config_arquivo(caminho):
    """Lê o config.json existente; {} se não existir ou estiver inválido."""
    try:
        dados = json.loads(Path(caminho).read_text(encoding="utf-8"))
    except Exception:
        return {}
    return dados if isinstance(dados, dict) else {}


def mesclar_e_salvar_config(caminho, atualizacoes):
    """Grava `atualizacoes` no arquivo de config, com merge e sem segredos.

    - Preserva as configurações que já estão no arquivo (merge, nunca
      sobrescrita cega com um dict vindo de outra fonte, como st.secrets).
    - Remove qualquer chave secreta, tanto das atualizações quanto do que
      já estiver gravado no arquivo (limpeza de vazamentos antigos).
    Retorna True se gravou, False em caso de erro de escrita.
    """
    atual = _ler_config_arquivo(caminho)
    atual.update(atualizacoes or {})
    limpa = sanitizar_config(atual)
    try:
        Path(caminho).write_text(
            json.dumps(limpa, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    except Exception:
        return False
    return True
