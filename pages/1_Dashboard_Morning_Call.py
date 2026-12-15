"""Dashboard web do Morning Call B3 (Streamlit + Plotly).

Lê os panos salvos em historico_json/ pelo iniciar.py / morning_call_ai.py e
exibe: KPIs de pré-abertura, mapa-múndi dos ativos, ranking de variações,
agenda econômica e o parecer do analista de IA. Não altera iniciar.py nem
morning_call_ai.py — apenas reusa as funções e dados deles.
"""
import hmac
import html
import json
import logging
import os
import re
import asyncio
import requests
import tempfile
import io
import math
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import edge_tts
import plotly.graph_objects as go
import streamlit as st
import yfinance as yf

from auth_gate import exigir_senha

# Gate também aqui: a URL direta desta página não pode contornar a senha.
exigir_senha(mostrar_sair=False)

from morning_call_ai import (
    HISTORICO_DIR,
    ATIVOS,
    MOEDAS,
    data_por_extenso,
    executar as executar_morning_call,
    SYSTEM_PROMPT_ANALISTA,
    SYSTEM_PROMPT_CHAT,
    obter_prompt_analista,
    salvar_prompt_custom,
    conversar_com_analista,
    CONFIG_PATH,
    carregar,
    carregar_config,
    obter_modelo_ollama,
    consultar_gemini,
    consultar_ollama,
    DIAS_SEMANA,
)
try:
    from ag_cal_eco import (
        carregar_fontes_noticias,
        salvar_fontes_noticias,
        rastrear_noticias_mercado,
        _url_seguro,
        _normalizar,
    )
except ImportError as exc:
    st.error("Erro ao importar modulos do agendador economico (ag_cal_eco).")
    st.exception(exc)
    st.stop()

# Import isolado do Painel Executivo: nunca derruba a importacao de app_web.py
# se o modulo novo falhar; a falha e tratada no ponto de renderizacao.
try:
    from painel_executivo.pagina_executiva import render_pagina_executiva
except Exception as _exc_painel:  # noqa: BLE001
    render_pagina_executiva = None
    _erro_painel_executivo = _exc_painel

# Placar determinístico de viés (módulo puro). Import tolerante: cache
# antigo no Streamlit Cloud não pode derrubar a página.
try:
    from placar_vies import comparar_com_parecer, obter_ou_calcular
except ImportError:
    comparar_com_parecer = None
    obter_ou_calcular = None

# Rodape de fontes/atrasos. Import tolerante pelo mesmo motivo do placar.
try:
    from executivo_helpers import render_rodape_atrasos
except ImportError:
    def render_rodape_atrasos():
        pass



def _html(bloco):
    """Remove espaco inicial de cada linha do HTML para nao virar bloco de codigo Markdown."""
    return "\n".join(linha.lstrip() for linha in bloco.splitlines())


st.markdown(
    _html("""
    <style>
    .vies-card {
        border: 1px solid rgba(255, 255, 255, 0.10);
        border-radius: 8px;
        padding: 12px 16px;
        background: #131a2a;
    }
    .vies-titulo {
        font-size: 12px;
        text-transform: uppercase;
        letter-spacing: 0.08em;
        color: #94a3b8;
        margin: 0 0 6px 0;
    }
    .vies-valor {
        font-size: 20px;
        font-weight: 700;
        margin: 0;
    }
    </style>
    """),
    unsafe_allow_html=True,
)

st.markdown(
    _html("""
    <style>
    .ao-vivo-bar {
        display: flex;
        gap: 12px;
        margin: 8px 0 16px 0;
    }
    .ao-vivo-card {
        flex: 1;
        border: 1px solid rgba(255, 255, 255, 0.10);
        border-radius: 10px;
        padding: 14px 18px;
        background: #0f172a;
        box-sizing: border-box;
    }
    .ao-vivo-titulo {
        font-size: 11px;
        text-transform: uppercase;
        letter-spacing: 0.12em;
        color: #64748b;
        margin: 0 0 4px 0;
    }
    .ao-vivo-subtitulo {
        font-size: 10px;
        color: #94a3b8;
        margin: 0 0 8px 0;
    }
    .ao-vivo-valor {
        font-size: 2.6rem;
        font-weight: 800;
        margin: 0 0 4px 0;
        letter-spacing: -0.5px;
    }
    .ao-vivo-delta {
        font-size: 1.3rem;
        font-weight: 700;
        margin: 0 0 6px 0;
    }
    .ao-vivo-status {
        font-size: 11px;
        font-weight: 600;
        margin: 0 0 8px 0;
    }
    .ao-vivo-ref {
        font-size: 1.05rem;
        color: #94a3b8;
        margin: 0;
    }
    .ao-vivo-atualizado {
        font-size: 9px;
        color: #64748b;
        margin-top: 6px;
        border-top: 1px solid rgba(255, 255, 255, 0.06);
        padding-top: 6px;
    }
    /* KPIs dos 6 cartões principais */
    [data-testid="stMetricValue"] {
        font-size: 2.3rem !important;
        font-weight: 700 !important;
    }
    [data-testid="stMetricDelta"] {
        font-size: 1.05rem !important;
    }
    /* Tabelas: Todas as cotações e Agenda Econômica */
    [data-testid="stDataFrame"] {
        font-size: 1.05rem !important;
    }
    </style>
    """),
    unsafe_allow_html=True,
)

BR_TZ = ZoneInfo("America/Sao_Paulo")

VOZES_TTS_PT_BR_STATIC = [
    "pt-BR-AntonioNeural",
    "pt-BR-FranciscaNeural",
    "pt-BR-ThalitaMultilingualNeural",
]


def _vozes_pt_br_disponiveis():
    """Lista todas as vozes pt-BR do edge-tts via list_voices().

    Em caso de falha de rede/import, cai para a lista estatica segura
    definida acima, nunca deixando a pagina quebrar.
    """
    if "vozes_tts_pt_br" in st.session_state:
        return st.session_state["vozes_tts_pt_br"]
    try:
        vs = asyncio.run(edge_tts.list_voices())
        pt = sorted({v.get("ShortName") for v in vs if v.get("Locale") == "pt-BR" and v.get("ShortName")})
        if pt:
            st.session_state["vozes_tts_pt_br"] = pt
            return pt
    except Exception:
        pass
    st.session_state["vozes_tts_pt_br"] = list(VOZES_TTS_PT_BR_STATIC)
    return list(VOZES_TTS_PT_BR_STATIC)


PRESETS_TTS = {
    "Padrão Âncora": {"rate": "+0%", "pitch": "+0Hz"},
    "Narrador Rápido": {"rate": "+15%", "pitch": "+0Hz"},
    "Grave/Cadenciado": {"rate": "-10%", "pitch": "-5Hz"},
    "Animado/Agudo": {"rate": "+5%", "pitch": "+8Hz"},
}

# Um ponto por país no mapa (1 única série = identidade de país; sem legenda por país).
PAIS_COORDS = {
    "Estados Unidos": (37.0902, -95.7129),
    "Japão": (36.2048, 138.2529),
    "Alemanha": (51.1657, 10.4515),
    "Reino Unido": (55.3781, -3.4360),
    "China": (35.8617, 104.1954),
    "Brasil": (-14.2350, -51.9253),
    "México": (23.6345, -102.5528),
    "África do Sul": (-30.5595, 22.9375),
    "Suíça": (46.8182, 8.2275),
    "Hong Kong": (22.3193, 114.1694),
}

PAIS_POR_ATIVO = {
    "S&P 500 Futuro": "Estados Unidos",
    "Nasdaq 100 Futuro": "Estados Unidos",
    "Índice VIX (Medo)": "Estados Unidos",
    "Russell 2000 Futuro": "Estados Unidos",
    "Petróleo WTI": "Estados Unidos",
    "Índice DXY (Dólar Global)": "Estados Unidos",
    "US 10Y (Treasury EUA)": "Estados Unidos",
    "Petróleo Brent": "Reino Unido",
    "Ouro": "Suíça",
    "Nikkei 225 (Japão)": "Japão",
    "Hang Seng (Hong Kong)": "Hong Kong",
    "DAX (Alemanha)": "Alemanha",
    "FTSE 100 (Reino Unido)": "Reino Unido",
    "Xangai Composite (China)": "China",
    "Euro Stoxx 50": "Alemanha",
    "Vale (ADR NYSE)": "Brasil",
    "Petrobras (ADR NYSE)": "Brasil",
    "EWZ (ETF Brasil EUA)": "Brasil",
    "Dólar vs Peso Mexicano": "México",
    "Dólar vs Rand Sul-Africano": "África do Sul",
}

COR_ALTA = "#0ca30c"   # status good (dark, >= 3:1) — sempre com label textual
COR_BAIXA = "#d03b3b"  # status critical (dark, >= 3:1) — sempre com label textual
COR_SERIE = "#3987e5"  # categorical slot 1, dark mode

COR_ALTA_EMERALDA = "#10B981"  # verde esmeralda para alta ao vivo
COR_BAIXA_CORAL = "#EF4444"    # vermelho coral para baixa ao vivo


try:
    _intervalo_ao_vivo = st.session_state.get("intervalo_ao_vivo", 10)
except Exception:
    # Fora de um script Streamlit (ex. testes/import direto): default seguro.
    _intervalo_ao_vivo = 10
_ttl_ao_vivo = min(max(1, _intervalo_ao_vivo - 1), 10)


def _fmt_valor(valor, formato=",.2f", prefixo="", sufixo="", fallback="N/D"):
    """Formata numero de forma segura contra None/NaN, nunca lança TypeError."""
    if valor is None:
        return fallback
    try:
        if isinstance(valor, float) and math.isnan(valor):
            return fallback
    except TypeError:
        return fallback
    return f"{prefixo}{format(float(valor), formato)}{sufixo}"


def _buscar_yahoo_chart(ticker):
    """Fallback leve via Yahoo chart endpoint quando yfinance retorna 401 (Invalid Crumb)."""
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?interval=1d&range=2d"
    if not _url_seguro(url):
        return None
    try:
        resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=5)
        resp.raise_for_status()
        meta = resp.json()["chart"]["result"][0]["meta"]
        preco = meta.get("regularMarketPrice")
        fechamento_ant = meta.get("chartPreviousClose")
        if preco is None or fechamento_ant is None:
            return None
        variacao = ((float(preco) - float(fechamento_ant)) / float(fechamento_ant)) * 100
        return {
            "ultimo_preco": round(float(preco), 2),
            "variacao_percentual": round(float(variacao), 2),
            "horario": datetime.now(BR_TZ).strftime("%H:%M:%S") + " BRT",
        }
    except Exception:
        return None


def _buscar_brl_awesomeapi():
    """Fallback para BRL=X via AwesomeAPI quando yfinance falha."""
    url = "https://economia.awesomeapi.com.br/json/last/USD-BRL"
    if not _url_seguro(url):
        return None
    try:
        resp = requests.get(url, timeout=4)
        resp.raise_for_status()
        preco = float(resp.json()["USDBRL"]["bid"])
        return {
            "ultimo_preco": round(preco, 4),
            "variacao_percentual": None,
            "horario": datetime.now(BR_TZ).strftime("%H:%M:%S") + " BRT",
        }
    except Exception:
        return None


@st.cache_data(ttl=_ttl_ao_vivo)
def buscar_cotacao_b3_ao_vivo():
    """Busca cotações ao vivo com TTL alinhado ao intervalo de atualizacao (ttl <= intervalo)
    para que o intervalo de 5s realmente busque dado fresco, sem saturar o yfinance.
    Inclui fallbacks contra HTTP 401 (Invalid Crumb) do Yahoo e para BRL=X."""
    agora_brt = lambda: datetime.now(BR_TZ).strftime("%H:%M:%S") + " BRT"
    vazio = lambda: {"ultimo_preco": None, "variacao_percentual": None, "horario": agora_brt()}

    def _buscar_yfinance(ticker):
        try:
            info = yf.Ticker(ticker).info
            preco = info.get("regularMarketPrice")
            variacao = info.get("regularMarketChangePercent")
            if preco is None:
                return None
            return {
                "ultimo_preco": round(float(preco), 2),
                "variacao_percentual": round(float(variacao), 2) if variacao is not None else None,
                "horario": agora_brt(),
            }
        except Exception:
            return None

    def _buscar_btc_fallback():
        """Cascata de endpoints publicos para BTC-USD quando o yfinance falha (timeout=4s, isolado)."""
        endpoints = [
            ("https://api.binance.com/api/v3/ticker/24hr?symbol=BTCUSDT",
             lambda d: float(d["lastPrice"])),
            ("https://api.coinbase.com/v2/prices/BTC-USD/spot",
             lambda d: float(d["data"]["amount"])),
        ]
        for url, extrair in endpoints:
            if not _url_seguro(url):
                continue
            try:
                resp = requests.get(url, timeout=4)
                resp.raise_for_status()
                preco = extrair(resp.json())
                return {
                    "ultimo_preco": round(float(preco), 2),
                    "variacao_percentual": None,
                    "horario": agora_brt(),
                }
            except Exception:
                continue
        return None

    resultados = {}
    for ticker, chave in (("^BVSP", "ibov"), ("EWZ", "ewz"), ("BRL=X", "usdbrl"),
                          ("DX-Y.NYB", "dxy"), ("BTC-USD", "btc")):
        dado = _buscar_yfinance(ticker)
        if dado is None:
            dado = _buscar_yahoo_chart(ticker)
        if dado is None and chave == "btc":
            dado = _buscar_btc_fallback()
        if dado is None and chave == "usdbrl":
            dado = _buscar_brl_awesomeapi()
        resultados[chave] = dado or vazio()
    return resultados


def status_pregao():
    """Retorna (texto, eh_aberto) com base no horário de Brasília (09h00-18h25 = pregão aberto).

    Respeita fim de semana e feriados da B3, ficando consistente com classificar_sessao_ativo:
    no fim de semana ou feriado o pregão nunca está aberto, mesmo que o relógio caia na janela 09-18h25.
    """
    agora = datetime.now(BR_TZ)
    if agora.weekday() >= 5:
        return "FECHADO / FIM DE SEMANA", False
    if _eh_feriado_b3(agora):
        return "FECHADO (FERIADO)", False
    inicio = agora.replace(hour=9, minute=0, second=0, microsecond=0)
    fim = agora.replace(hour=18, minute=25, second=0, microsecond=0)
    eh_aberto = inicio <= agora <= fim
    return ("Pregão Aberto" if eh_aberto else "Pré-Abertura / Fechado", eh_aberto)


# Datas fixas de feriado da B3 (lista fixa; os moveis sao calculados dinamicamente abaixo).
FERIADOS_B3_DATAS_FIXAS = {(1, 1), (21, 4), (7, 9), (12, 10), (2, 11), (15, 11), (25, 12)}


def _domingo_de_pascoa(ano):
    """Domingo de Pascoa pelo algoritmo de Meeus/Butcher (calendario gregoriano)."""
    a = ano % 19
    b = ano // 100
    c = ano % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    dia = ((h + l - 7 * m + 114) % 31) + 1
    return date(ano, mes, dia)


def _feriados_moveis_b3(agora):
    """Feriados moveis da B3 para o ano da data, em horario de Brasilia."""
    pascoa = _domingo_de_pascoa(agora.year)
    return {
        pascoa - timedelta(days=48),  # segunda-feira de Carnaval
        pascoa - timedelta(days=47),  # terca-feira de Carnaval
        pascoa - timedelta(days=2),   # sexta-feira Santa
        pascoa + timedelta(days=60),  # Corpus Christi
    }


def _eh_feriado_b3(agora):
    if (agora.day, agora.month) in FERIADOS_B3_DATAS_FIXAS:
        return True
    return agora.date() in _feriados_moveis_b3(agora)


_STATUS_COR = [
    ("ONLINE 24/7", "#10B981"),
    ("ONLINE (PREGAO)", "#10B981"),
    ("ONLINE (EUA)", "#10B981"),
    ("ONLINE (ASIA)", "#10B981"),
    ("ONLINE (EUROPA)", "#10B981"),
    ("PRE-ABERTURA", "#3B82F6"),
    ("PRE-MERCADO EUA", "#3B82F6"),
    ("AFTER-MARKET", "#3B82F6"),
    ("AFTER-MARKET EUA", "#3B82F6"),
    ("FORA DO HORARIO", "#F59E0B"),
    ("FECHADO / FIM DE SEMANA", "#94A3B8"),
    ("FECHADO", "#EF4444"),
]


def cor_status(label):
    for prefixo, cor in _STATUS_COR:
        if label.startswith(prefixo):
            return cor
    return "#94A3B8"


def badge_html(label):
    return (
        f'<span class="badge-status" style="background:{cor_status(label)};color:#ffffff;'
        f"border-radius:6px;padding:1px 8px;font-size:11px;font-weight:700"
        f'">{html.escape(label)}</span>'
    )


def classificar_sessao_ativo(categoria, nome, agora=None):
    """Classifica a sessao de mercado do ativo no horario de Brasilia (ZoneInfo America/Sao_Paulo).

    Retorna (label, esta_online). Janelas de EUA/Asia/Europa sao aproximadas em horario de Brasilia.
    """
    agora = agora or datetime.now(BR_TZ)
    nome_n = _normalizar(nome or "")
    cat_n = _normalizar(categoria or "")
    eh_cripto = ("btc" in nome_n or "bitcoin" in nome_n or cat_n == "cripto & liquidez")
    if eh_cripto:
        return "ONLINE 24/7", True
    if agora.weekday() >= 5:
        return "FECHADO / FIM DE SEMANA", False
    if "brasil" in cat_n or "adrs" in cat_n:
        if _eh_feriado_b3(agora):
            return "FECHADO (FERIADO)", False
        pre = agora.replace(hour=9, minute=45)
        abertura = agora.replace(hour=10, minute=0)
        fechamento = agora.replace(hour=17, minute=30)
        after = agora.replace(hour=18, minute=0)
        if pre <= agora < abertura:
            return "PRE-ABERTURA", True
        if abertura <= agora < fechamento:
            return "ONLINE (PREGAO)", True
        if fechamento <= agora <= after:
            return "AFTER-MARKET", True
        return "FORA DO HORARIO", False
    if "asia" in cat_n:
        if agora.hour >= 21 or agora.hour < 6:
            return "ONLINE (ASIA)", True
        return "FORA DO HORARIO", False
    if "europa" in cat_n:
        manha = agora.replace(hour=4, minute=0)
        tarde = agora.replace(hour=12, minute=0)
        if manha <= agora <= tarde:
            return "ONLINE (EUROPA)", True
        return "FORA DO HORARIO", False
    # EUA (futuros, acoes, commodities e moedas globais) - janela aproximada em Brasilia.
    pre = agora.replace(hour=8, minute=0)
    abertura = agora.replace(hour=10, minute=30)
    fechamento = agora.replace(hour=17, minute=0)
    after = agora.replace(hour=20, minute=0)
    if pre <= agora < abertura:
        return "PRE-MERCADO EUA", True
    if abertura <= agora < fechamento:
        return "ONLINE (EUA)", True
    if fechamento <= agora <= after:
        return "AFTER-MARKET EUA", True
    return "FORA DO HORARIO", False


def render_status_mercados(dados):
    """Exibe o estado de sessao de cada mercado/ativo com badges (hora de Brasilia)."""
    agora = datetime.now(BR_TZ)
    grupos = {}
    for cat, itens in (dados or {}).get("cotacoes", {}).items():
        for nome, v in itens.items():
            label, online = classificar_sessao_ativo(cat, nome, agora)
            grupos.setdefault(cat, []).append((nome, label, online, v))

    online_agora = sorted(
        {nome for itens in grupos.values() for nome, label, online, _v in itens if online}
    )
    fora_agora = sorted(
        {nome for itens in grupos.values() for nome, label, online, _v in itens if not online}
    )

    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**Mercados ONLINE agora:** " + (", ".join(online_agora) or "ninghum"))
    with c2:
        st.markdown("**Fechado / fora do horário:** " + (", ".join(fora_agora) or "ninghum"))

    linhas = []
    for cat, itens in grupos.items():
        badges = " ".join(
            f"{html.escape(nome)} {badge_html(label)}" for nome, label, _online, _v in itens
        )
        precos = " | ".join(
            f"{html.escape(nome)}: {v['ultimo_preco']:,.2f}"
            if v["ultimo_preco"] is not None
            else f"{html.escape(nome)}: N/D"
            for nome, _label, _online, v in itens
        )
        linhas.append(
            "<div class='linha-status'><strong>" + html.escape(cat) + "</strong>: " + badges
            + "<br><span class='ref-status'>" + precos + "</span></div>"
        )

    st.markdown("#### Situacao de mercado ao vivo (hora de Brasilia)")
    st.markdown(
        "<style>"
        ".linha-status{margin:6px 0;padding:6px 10px;border:1px solid rgba(255,255,255,0.08);"
        "border-radius:8px;background:#0f172a}"
        ".ref-status{font-size:12px;color:#94a3b8;margin-top:4px;display:block}"
        ".badge-status{margin-left:6px}"
        "</style>" + "".join(linhas),
        unsafe_allow_html=True,
    )
    st.caption(
        "Nota tecnica: sessoes de EUA/Asia/Europa seguem janelas aproximadas em horario de "
        "Brasilia; feriados moveis (ex. Carnaval, Sexta-feira Santa) nao estao cobertos pela "
        "lista fixa de feriados da B3. Cotacoes ao vivo via yfinance podem apresentar atraso "
        "(feed com delay) em certos ativos e nao devem ser usadas para execucao de ordens."
    )


@st.fragment(run_every=st.session_state.get("intervalo_ao_vivo", 10))
def render_barra_ao_vivo():
    """Renderiza os cartoes de destaque ao vivo no topo da Visao Geral (intervalo selecionado na UI).

    Toda formatacao numerica passa por _fmt_valor, que nunca lança TypeError mesmo quando
    yfinance retorna None (ex. HTTP 401 Invalid Crumb no servidor Linux da nuvem).
    """
    cotacoes = buscar_cotacao_b3_ao_vivo()
    texto_status, eh_aberto = status_pregao()

    ibov = cotacoes["ibov"]
    ewz = cotacoes["ewz"]
    usdbrl = cotacoes["usdbrl"]
    dxy = cotacoes["dxy"]
    btc = cotacoes["btc"]

    # --- Cartão esquerdo: ÍNDICE B3 (IBOV / WIN) ---
    preco_ibov = ibov["ultimo_preco"]
    var_ibov = ibov["ultimo_preco"] is not None and ibov["variacao_percentual"] is not None
    cor_ibov = COR_ALTA_EMERALDA if var_ibov and ibov["variacao_percentual"] > 0 else (
        COR_BAIXA_CORAL if var_ibov else "#94a3b8"
    )
    delta_ibov = _fmt_valor(ibov["variacao_percentual"], "+.2f", "", "%") if var_ibov else "N/D"
    exibir_ewz = not eh_aberto and ewz["variacao_percentual"] is not None
    ref_ewz = (
        f"• EWZ ao vivo: {_fmt_valor(ewz['variacao_percentual'], '+.2f', '', '%')}"
        if exibir_ewz else ""
    )
    ref_ewz_html = f'<p class="ao-vivo-ref" style="font-size: 16px;">{ref_ewz}</p>' if ref_ewz else ""

    col1, col2, col3 = st.columns(3)
    with col1:
        st.markdown(
            _html(f"""
            <div class="ao-vivo-card">
                <p class="ao-vivo-titulo">ÍNDICE B3 — IBOV / WIN</p>
                <p class="ao-vivo-valor" style="font-size: 46px; font-weight: 800; line-height: 1.15; margin: 6px 0;">{_fmt_valor(preco_ibov, ',.2f', '', ' pts')}</p>
                <p class="ao-vivo-delta" style="color:{cor_ibov}; font-size: 24px; font-weight: 700; margin-bottom: 6px;">{delta_ibov}</p>
                <p class="ao-vivo-status" style="font-size: 16px;">{texto_status}</p>
                {ref_ewz_html}
                <p class="ao-vivo-atualizado">Atualizado: {ibov['horario']}</p>
            </div>
            """),
            unsafe_allow_html=True,
        )

    # --- Cartão direito: DÓLAR COMERCIAL (USDBRL / WDO) ---
    preco_usd = usdbrl["ultimo_preco"]
    var_usd = usdbrl["ultimo_preco"] is not None and usdbrl["variacao_percentual"] is not None
    cor_usd = COR_ALTA_EMERALDA if var_usd and usdbrl["variacao_percentual"] > 0 else (
        COR_BAIXA_CORAL if var_usd else "#94a3b8"
    )
    delta_usd = _fmt_valor(usdbrl["variacao_percentual"], "+.2f", "", "%") if var_usd else "N/D"
    pts_usd = _fmt_valor(preco_usd * 1000, ",.0f") if preco_usd else "N/D"
    pts_usd = pts_usd.replace(",", ".") if preco_usd else "N/D"
    var_dxy = dxy["variacao_percentual"] is not None
    ref_dxy = (
        f"• DXY: {_fmt_valor(dxy['variacao_percentual'], '+.2f', '', '%')}" if var_dxy else ""
    )
    ref_dxy_html = f'<p class="ao-vivo-ref" style="font-size: 16px;">{ref_dxy}</p>' if ref_dxy else ""

    with col2:
        st.markdown(
            _html(f"""
            <div class="ao-vivo-card">
                <p class="ao-vivo-titulo">DÓLAR COMERCIAL — USDBRL / WDO</p>
                <p class="ao-vivo-valor" style="font-size: 46px; font-weight: 800; line-height: 1.15; margin: 6px 0;">R$ {_fmt_valor(preco_usd, ',.4f', '', '')}</p>
                <p class="ao-vivo-delta" style="color:{cor_usd}; font-size: 24px; font-weight: 700; margin-bottom: 6px;">{delta_usd}</p>
                <p class="ao-vivo-status" style="font-size: 16px;">{pts_usd} pts</p>
                {ref_dxy_html}
                <p class="ao-vivo-atualizado">Atualizado: {usdbrl['horario']}</p>
            </div>
            """),
            unsafe_allow_html=True,
        )

    # --- Cartão direito: BITCOIN (BTC-USD), cripto 24/7 — termômetro de risco global (WIN/WDO) ---
    preco_btc = btc["ultimo_preco"]
    var_btc = btc["ultimo_preco"] is not None and btc["variacao_percentual"] is not None
    cor_btc = COR_ALTA_EMERALDA if var_btc and btc["variacao_percentual"] > 0 else (
        COR_BAIXA_CORAL if var_btc else "#94a3b8"
    )
    delta_btc = _fmt_valor(btc["variacao_percentual"], "+.2f", "", "%") if var_btc else "N/D"

    with col3:
        st.markdown(
            _html(f"""
            <div class="ao-vivo-card">
                <p class="ao-vivo-titulo">BITCOIN — BTC-USD (CRIPTO 24/7)</p>
                <p class="ao-vivo-valor" style="font-size: 46px; font-weight: 800; line-height: 1.15; margin: 6px 0;">$ {_fmt_valor(preco_btc, ',.2f', '', '')}</p>
                <p class="ao-vivo-delta" style="color:{cor_btc}; font-size: 24px; font-weight: 700; margin-bottom: 6px;">{delta_btc}</p>
                <p class="ao-vivo-status" style="font-size: 16px;">ONLINE 24/7</p>
                <p class="ao-vivo-ref">Risco global para WIN/WDO</p>
                <p class="ao-vivo-atualizado">Atualizado: {btc['horario']}</p>
            </div>
            """),
            unsafe_allow_html=True,
        )


def listar_historicos():
    if not HISTORICO_DIR.exists():
        return []
    return sorted(HISTORICO_DIR.glob("panorama_*.json"), reverse=True)


def achar(dados, nome):
    for itens in (dados or {}).get("cotacoes", {}).values():
        if nome in itens:
            return itens[nome]
    return None


def delta_label(var):
    if var is None:
        return "N/D", "#94a3b8"
    if var > 0.05:
        return f"+{var:.2f}% (alta)", COR_ALTA
    if var < -0.05:
        return f"{var:.2f}% (baixa)", COR_BAIXA
    return f"{var:+.2f}% (lateral)", "#94a3b8"


def limpar_estrelas(s):
    s = re.sub(r"\[.*?\]", "", s or "")
    s = s.replace("***", "Alto").replace("**", "Médio").replace("*", "Baixo").strip()
    return s or "-"


def limpar_texto_para_audio(texto):
    """Remove marcações visuais que soariam estranhas quando lidas em voz alta."""
    if not texto:
        return ""
    t = texto
    t = t.replace("========", " ").replace("=====", " ")
    t = t.replace("***", " ").replace("**", " ").replace("*", " ")
    t = t.replace("#", " ")
    t = re.sub(r"\s+", " ", t).strip()
    return t


async def _synthesizar_audio_edge_tts(texto, caminho_saida, voz="pt-BR-AntonioNeural", rate="+0%", pitch="+0Hz"):
    """Gera arquivo MP3 com edge-tts (voz pt-BR, rate e pitch ajustaveis)."""
    communicate = edge_tts.Communicate(
        texto,
        voice=voz,
        rate=rate,
        pitch=pitch,
    )
    await communicate.save(caminho_saida)


def gerar_audio_edge_tts(texto, voz="pt-BR-AntonioNeural", rate="+0%", pitch="+0Hz"):
    """Retorna bytes MP3 do texto narrado via edge-tts."""
    texto_limpo = limpar_texto_para_audio(texto)
    if not texto_limpo:
        return b""
    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
        caminho_tmp = tmp.name
    try:
        asyncio.run(_synthesizar_audio_edge_tts(texto_limpo, caminho_tmp, voz=voz, rate=rate, pitch=pitch))
        with open(caminho_tmp, "rb") as f:
            return f.read()
    finally:
        try:
            os.unlink(caminho_tmp)
        except Exception:
            pass




def extrair_vies(texto):
    if not texto:
        return None, None
    linhas = texto.splitlines()
    # _normalizar devolve minusculo e sem acentos: casa com ou sem acento/caixa.
    # Devolve so o vies ('VIES DE ALTA'), mesmo se a IA emendar o texto
    # seguinte na mesma linha (ex.: 'VIES DE ALTA Bom dia, investidor!').
    def _valor(linha):
        if not linha:
            return None
        m = re.search(r"vies(?:\s+de)?\s+(alta|baixa|lateral)", _normalizar(linha))
        if m:
            return f"VIES DE {m.group(1).upper()}"
        return linha.split(":", 1)[-1].strip() or None

    win = next((l for l in linhas if "mini indice" in _normalizar(l)), None)
    wdo = next((l for l in linhas if "mini dolar" in _normalizar(l)), None)
    return _valor(win), _valor(wdo)


def fig_mapa(dados):
    grupos = {}
    for itens in dados["cotacoes"].values():
        for nome, v in itens.items():
            pais = PAIS_POR_ATIVO.get(nome)
            if pais:
                grupos.setdefault(pais, []).append((nome, v))

    lat, lon, texto, cores = [], [], [], []
    for pais, ativos in grupos.items():
        la, lo = PAIS_COORDS[pais]
        lat.append(la)
        lon.append(lo)
        linhas = [
            f"{nome}: {v['ultimo_preco']:,.2f} ({v['variacao_percentual']:+.2f}%)"
            for nome, v in ativos
        ]
        texto.append(f"<b>{pais}</b><br>" + "<br>".join(linhas))
        cores.append(COR_SERIE)

    fig = go.Figure(
        go.Scattergeo(
            lat=lat,
            lon=lon,
            mode="markers",
            marker=dict(size=13, color=cores),
            hovertemplate="%{text}<extra></extra>",
            text=texto,
            name="Ativos",
        )
    )
    fig.update_geos(
        projection_type="natural earth",
        showland=True,
        landcolor="#131a2a",
        subunitcolor="#2c2c2a",
        showcountries=True,
        showocean=True,
        oceancolor="#0d0d0d",
        lakecolor="#0d0d0d",
    )
    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor="#0d0d0d",
        plot_bgcolor="#0d0d0d",
        font=dict(color="#f0efec", size=12),
        margin=dict(l=0, r=0, t=28, b=0),
        height=560,
        showlegend=False,
        title=dict(text="Mapa-múndi — ativos monitorados (clique para ver valores)", x=0.02),
    )
    return fig


def fig_ranking(dados):
    rows = []
    for cat, itens in dados["cotacoes"].items():
        for nome, v in itens.items():
            rows.append(
                {
                    "categoria": cat,
                    "ativo": nome,
                    "ticker": v["ticker"],
                    "preco": v["ultimo_preco"],
                    "variacao": v["variacao_percentual"],
                }
            )
    rows.sort(key=lambda r: (r["variacao"] is None, r["variacao"] or -999), reverse=True)

    cores = [COR_ALTA if (r["variacao"] or 0) > 0 else COR_BAIXA for r in rows]
    valores = [r["variacao"] or 0 for r in rows]
    min_val = min(valores)
    max_val = max(valores)
    fig = go.Figure(
        go.Bar(
            x=valores,
            y=[r["ativo"] for r in rows],
            orientation="h",
            marker_color=cores,
            text=[f"{v:+.2f}%" for v in valores],
            textposition="outside",
            textfont=dict(color="#f8fafc", size=14),
            hovertemplate="%{y}: %{x:+.2f}%<extra></extra>",
        )
    )
    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor="#0d0d0d",
        plot_bgcolor="#0d0d0d",
        font=dict(color="#f0efec", size=12),
        margin=dict(l=10, r=10, t=28, b=40),
        height=420,
        showlegend=False,
        uniformtext_minsize=13,
        uniformtext_mode="show",
        xaxis=dict(
            title="Variação do dia (%)",
            gridcolor="#2c2c2a",
            zerolinecolor="#64748b",
            range=[min_val * 1.25, max_val * 1.35],
        ),
        yaxis=dict(autorange="reversed", gridcolor="#2c2c2a"),
        title=dict(text="Ranking de variação dos ativos (maior → menor)", x=0.02),
    )
    return fig, rows


def mapa_interativo_html(dados):
    """Mapa-múndi com contorno geográfico real do Plotly (Scattergeo) e lista lateral sincronizada por hover."""
    grupos = {}
    for cat, itens in dados["cotacoes"].items():
        for nome, v in itens.items():
            pais = PAIS_POR_ATIVO.get(nome)
            if pais:
                grupos.setdefault(pais, []).append((nome, v))

    lat, lon, texto, pontos = [], [], [], []
    for pais, ativos in grupos.items():
        la, lo = PAIS_COORDS[pais]
        lat.append(la)
        lon.append(lo)
        v = ativos[0][1]
        var = v["variacao_percentual"]
        tem_dado = v["ultimo_preco"] is not None
        if tem_dado and var is not None and var >= 0:
            cor = COR_ALTA_EMERALDA
            classe = "alta"
        elif tem_dado and var is not None and var < 0:
            cor = COR_BAIXA_CORAL
            classe = "baixa"
        else:
            cor = "#94a3b8"
            classe = "neutro"
        preco_txt = f"{v['ultimo_preco']:,.2f}" if v["ultimo_preco"] is not None else "N/D"
        var_txt = f"{var:+.2f}%" if var is not None else "N/D"
        texto.append(f"{pais} — {ativos[0][0]}: {preco_txt} ({var_txt})")
        pontos.append(
            {
                "pais": pais,
                "ativo": ativos[0][0],
                "preco": v["ultimo_preco"],
                "var": var,
                "classe": classe,
                "cor": cor,
            }
        )

    fig = go.Figure(
        go.Scattergeo(
            lat=lat,
            lon=lon,
            mode="markers",
            marker=dict(size=13, color=[p.get("cor", "#10B981" if p.get("var", 0) >= 0 else "#EF4444") for p in pontos]),
            text=texto,
            hoverinfo="text",
            name="Ativos",
        )
    )
    fig.update_geos(
        showland=True,
        landcolor="#1e293b",
        showocean=True,
        oceancolor="#0b0f19",
        showcountries=True,
        countrycolor="#334155",
        projection_type="natural earth",
    )
    fig.update_layout(
        autosize=True,
        template="plotly_dark",
        paper_bgcolor="#0b0f19",
        plot_bgcolor="#0b0f19",
        font=dict(color="#f0efec", size=12),
        margin=dict(l=0, r=0, t=10, b=0),
        height=560,
        showlegend=False,
    )

    plotly_html = fig.to_html(
        include_plotlyjs="cdn",
        full_html=False,
        config={"displayModeBar": False},
    )

    div_match = re.search(r'<div id="([^"]+)"', plotly_html)
    div_id = div_match.group(1) if div_match else None

    linhas = []
    for i, p in enumerate(pontos):
        preco = f"{p['preco']:,.2f}" if p["preco"] is not None else "N/D"
        var = f"{p['var']:+.2f}%" if p["var"] is not None else "N/D"
        tooltip_txt = f"{p['pais']} — {p['ativo']}: {preco} ({var})"
        linhas.append(
            "<div class='linha' data-idx='{}' title='{}'>"
            "<span class='nome'>{}</span>"
            "<span class='ativo'>{}</span>"
            "<span class='var {}'>{}</span>"
            "</div>".format(i, tooltip_txt, p["pais"], p["ativo"], p["classe"], var)
        )

    lista_html = "".join(linhas)
    pontos_json = json.dumps(pontos)

    template = (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        "<style>"
        "*{box-sizing:border-box;margin:0;padding:0}"
        "body{margin:0;background:#0b0f19;color:#f0efec;font-family:system-ui,sans-serif;height:100%;overflow:hidden;display:flex;flex-direction:column}"
        ".cabecalho{flex:0 0 auto;padding:10px 12px;font-size:13px;font-weight:700;color:#94a3b8}"
        ".container{display:flex;gap:16px;align-items:stretch;width:100%;height:560px}"
        "#mapa-container{flex:2.2;min-width:0;height:100%;background:#0b0f19}"
        ".lista{flex:1;overflow-y:auto;border-left:1px solid #1e293b;padding:12px;background:#0b0f19}"
        ".linha{display:flex;justify-content:space-between;align-items:center;padding:7px 10px;border-radius:6px;cursor:pointer;margin-bottom:6px;border:1px solid transparent}"
        ".linha:hover{background:#131a2a;border-color:#334155}"
        ".linha.ativo{background:#131a2a;border-color:#F59E0B}"
        ".nome{font-weight:700;font-size:13px}"
        ".ativo{font-size:12px;color:#94a3b8;margin-right:8px}"
        ".var{font-size:12px;font-weight:700}"
        ".var.alta{color:#10B981}"
        ".var.baixa{color:#EF4444}"
        ".var.neutro{color:#94a3b8}"
        "#tooltip{position:absolute;pointer-events:none;background:#0f172a;border:1px solid #334155;"
        "padding:8px 10px;border-radius:7px;font-size:12px;color:#f0efec;display:none;z-index:20;"
        "box-shadow:0 4px 12px rgba(0,0,0,0.45);max-width:220px;white-space:nowrap}"
        "#tooltip b{color:#f0efec}"
        "</style></head><body>"
        "<div class='cabecalho'>Mapa-Múndi — Mercados Globais Monitorados</div>"
        "<div id='tooltip'></div>"
        "<div class='container'>"
        "<div id='mapa-container'>__PLOTLY_HTML__</div>"
        "<div class='lista' id='lista'>__LISTA_HTML__</div>"
        "</div>"
        "<script>"
        "const divId = '__DIV_ID__';"
        "const pontos = __PONTOS_JSON__;"
        "const gd = divId ? document.getElementById(divId) : null;"
        "const tooltip = document.getElementById('tooltip');"
        "function destacar(idx){"
        "  document.querySelectorAll('.linha').forEach(el=>el.classList.remove('ativo'));"
        "  const linha = document.querySelector('.linha[data-idx=\"'+idx+'\"]');"
        "  if(linha) linha.classList.add('ativo');"
        "  if(gd && Plotly.Fx && Plotly.Fx.hover){ Plotly.Fx.hover(gd, [{curveNumber:0, pointNumber:Number(idx)}]); }"
        "  const p = pontos[idx];"
        "  const preco = p.preco !== null ? p.preco.toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2}) : 'N/D';"
        "  const varTxt = p.var !== null ? (p.var>=0?'+':'')+p.var.toFixed(2)+'%' : 'N/D';"
        "  const cls = p.var !== null ? (p.var>=0?'alta':(p.var<0?'baixa':'neutro')) : 'neutro';"
        "  tooltip.innerHTML = '<div><b>'+p.pais+'</b> — '+p.ativo+'</div>'"
        "    + '<div style=\"font-size:11px;color:#94a3b8;margin-top:3px\">Preço: '+preco+'</div>'"
        "    + '<div style=\"font-size:11px;font-weight:700;margin-top:2px\">Variação: <span class=\"'+cls+'\">'+varTxt+'</span></div>';"
        "  tooltip.style.display = 'block';"
        "}"
        "function restaurar(){"
        "  document.querySelectorAll('.linha').forEach(el=>el.classList.remove('ativo'));"
        "  if(gd && Plotly.Fx && Plotly.Fx.unhover){ Plotly.Fx.unhover(gd); }"
        "  tooltip.style.display = 'none';"
        "}"
        "document.querySelectorAll('.linha').forEach(el=>{"
        "  el.addEventListener('mouseover',()=>destacar(el.getAttribute('data-idx')));"
        "  el.addEventListener('mouseout',restaurar);"
        "});"
        "document.addEventListener('mousemove',(e)=>{"
        "  if(tooltip.style.display === 'block'){"
        "    tooltip.style.left = (e.clientX + 14) + 'px';"
        "    tooltip.style.top = (e.clientY + 10) + 'px';"
        "  }"
        "});"
        "</script></body></html>"
    )
    return (template.replace("__PLOTLY_HTML__", plotly_html)
                    .replace("__LISTA_HTML__", lista_html)
                    .replace("__DIV_ID__", div_id or "")
                    .replace("__PONTOS_JSON__", pontos_json))


# ----------------------------- UI -----------------------------

dados, arquivos = carregar()

# Coleta automática inicial na nuvem (historico_json vazio)
if dados is None:
    with st.spinner("Coletando dados globais, agenda econômica e gerando parecer do Gemini..."):
        try:
            executar_morning_call()
        except Exception as e:
            st.error(f"Falha na coleta automática inicial: {e}")
            st.stop()
    st.rerun()

with st.sidebar:
    st.title("Morning Call B3")
    st.caption("Ecossistema de análise pré-abertura • B3")
    st.divider()
    pagina = st.radio(
        "Navegação",
        ["Visão Geral", "Ranking", "Agente Rastreador Econômico", "Análise da Inteligência", "Painel Executivo", "Histórico"],
        label_visibility="collapsed",
    )
    st.divider()
    if arquivos:
        nomes = [a.name for a in arquivos]
        idx = 0
        selecionado = st.selectbox("Pano de dados", nomes, index=0)
        dados, _ = carregar(Path(HISTORICO_DIR, selecionado))
    else:
        selecionado = None
    st.divider()
    if st.button("Atualizar dados agora (rodar Morning Call)", width="stretch"):
        with st.spinner("Coletando cotações, agenda e gerando parecer de IA..."):
            try:
                executar_morning_call()
            except Exception as e:
                st.error(f"Falha ao executar o Morning Call: {e}")
        st.rerun()
    st.caption(
        f"Último pano: {selecionado}" if selecionado else "Sem pano de dados disponível."
    )

    # Filtros da agenda (so aparecem na pagina correspondente)
    if pagina == "Agente Rastreador Econômico" and dados:
        st.divider()
        agenda = dados.get("agenda_economica", [])
        if agenda:
            moedas_opcoes = ["Todos"] + sorted(
                {e.get("moeda", "") for e in agenda if e.get("moeda")}
            )
            st.selectbox(
                "Moeda/Pais",
                moedas_opcoes,
                index=0,
                key="filtro_moeda",
            )
            st.selectbox(
                "Importancia",
                ["Todas", "Somente Alto Impacto (***)"],
                index=0,
                key="filtro_imp",
            )
        else:
            st.selectbox("Moeda/Pais", ["Todos"], index=0, key="filtro_moeda")
            st.selectbox("Importancia", ["Todas"], index=0, key="filtro_imp")

if dados is None:
    st.warning("Nenhum pano de dados encontrado em historico_json/. Execute o Morning Call pelo menu (opção 1) ou pelo botão acima.")
    st.stop()

hora = dados.get("data_hora_brasilia", "")
modelo = dados.get("modelo_ia_utilizado", "-")
st.title("Morning Call B3 — Pré-Abertura")
st.caption(f"Pano: {hora}  •  Modelo de IA: {modelo}")

if pagina == "Visão Geral":
    intervalo_opcoes = [5, 10, 30, 60]
    intervalo = st.session_state.get("intervalo_ao_vivo", intervalo_opcoes[1])
    intervalo = st.selectbox(
        "Atualizar ao vivo a cada (segundos)",
        intervalo_opcoes,
        index=intervalo_opcoes.index(intervalo),
        key="intervalo_ao_vivo",
        help="Intervalo menor consome mais requisicoes ao yfinance; acima de 10s reduz rate limit.",
    )
    # Garante que a troca do seletor reassine o fragmento com o novo run_every.
    if st.session_state.get("_intervalo_aplicado") != intervalo:
        st.session_state["_intervalo_aplicado"] = intervalo
        st.rerun()
    render_barra_ao_vivo()
    destaques = [
        ("S&P 500 Futuro", "S&P 500"),
        ("Nasdaq 100 Futuro", "Nasdaq 100"),
        ("Índice DXY (Dólar Global)", "DXY"),
        ("US 10Y (Treasury EUA)", "Treasury 10Y"),
        ("Índice VIX (Medo)", "VIX"),
        ("Ouro", "Ouro"),
    ]
    cols = st.columns(len(destaques))
    for col, (nome, rotulo) in zip(cols, destaques):
        v = achar(dados, nome)
        with col:
            if v:
                delta, cor = delta_label(v["variacao_percentual"])
                st.metric(rotulo, f"{v['ultimo_preco']:,.2f}", delta=delta)
            else:
                st.metric(rotulo, "N/D")
    st.divider()
    st.components.v1.html(mapa_interativo_html(dados), height=640, scrolling=False)
    render_status_mercados(dados)

elif pagina == "Ranking":
    fig, rows = fig_ranking(dados)
    st.plotly_chart(fig, width="stretch")
    st.subheader("Tabela de ranking")
    st.dataframe(
        [
            {
                "Ativo": r["ativo"],
                "Ticker": r["ticker"],
                "Categoria": r["categoria"],
                "Preço": f"{r['preco']:,.2f}" if r["preco"] is not None else "N/D",
                "Variação": f"{r['variacao']:+.2f}%",
            }
            for r in rows
        ],
        width="stretch",
        hide_index=True,
    )

elif pagina == "Agente Rastreador Econômico":
    hoje = datetime.now(BR_TZ)
    data_extenso = dados.get("agenda_data_extenso") or data_por_extenso(hoje)
    st.subheader(f"Agente Rastreador Econômico — {data_extenso}")
    fontes = dados.get("fontes_consultadas", [])
    if fontes:
        st.caption("Fontes da coleta: " + "  |  ".join(fontes))
    agenda = dados.get("agenda_economica", [])
    filtro_moeda = st.session_state.get("filtro_moeda", "Todos")
    filtro_imp = st.session_state.get("filtro_imp", "Todas")
    linhas = []
    for e in agenda:
        moeda = e.get("moeda", "")
        if filtro_moeda != "Todos" and moeda != filtro_moeda:
            continue
        importancia = limpar_estrelas(e.get("estrelas", ""))
        if filtro_imp == "Somente Alto Impacto (***)" and importancia != "Alto":
            continue
        linhas.append(
            {
                "Hora": e["horario"],
                "Moeda": moeda,
                "Evento": e["evento"],
                "Importância": importancia,
                "Projeção": e["forecast"],
                "Anterior": e["previous"],
                "Fonte": e.get("fonte", "-"),
                "Categorias": ", ".join(e.get("categorias") or []),
            }
        )
    st.markdown("#### 📅 Calendário Econômico do Dia")
    if linhas:
        st.dataframe(
            linhas,
            width="stretch",
            hide_index=True,
        )
    else:
        st.info("Sem eventos econômicos agendados para hoje com esses filtros.")

    st.divider()
    st.markdown("#### 🗞️ Caçador de Notícias do Mercado")
    col_fonte, col_botao = st.columns([4, 1])
    with col_fonte:
        nova_fonte = st.text_input(
            "Adicionar fonte de notícias (URL/RSS)",
            placeholder="https://exemplo.com/feed",
            key="nova_fonte_rss",
        )
    with col_botao:
        adicionar = st.button("Adicionar Fonte", width="stretch")
    if adicionar and nova_fonte:
        if not _url_seguro(nova_fonte):
            st.error(
                "URL não permitida: use http/https e não aponte para endereços locais ou privados."
            )
        else:
            fontes_salvas = carregar_fontes_noticias()
            if nova_fonte not in fontes_salvas:
                fontes_salvas.append(nova_fonte)
                salvar_fontes_noticias(fontes_salvas)
                st.success("Fonte adicionada.")
            else:
                st.info("Fonte já cadastrada.")
    fontes_usuario = carregar_fontes_noticias()
    with st.spinner("Rastreando notícias do mercado..."):
        noticias = rastrear_noticias_mercado(fontes_usuario)
    if noticias:
        for n in noticias[:20]:
            titulo = html.escape(n["titulo"]).replace("[", "\\[").replace("]", "\\]")
            link = n["link"]
            fonte = html.escape(n["fonte"])
            categorias = n.get("categorias") or []
            score = int(n.get("score_win_wdo") or 0)
            rotulo_cats = f"  [{', '.join(categorias)}]" if categorias else ""
            rotulo_score = f"  ⚡ WIN/WDO {score}" if score else ""
            if link and link.startswith(("http://", "https://")):
                st.markdown(f"- [{titulo}]({link})  _{fonte}_{rotulo_cats}{rotulo_score}")
            else:
                st.markdown(f"- {titulo}  _{fonte}_{rotulo_cats}{rotulo_score}")
    else:
        st.info("Nenhuma notícia capturada no momento.")

elif pagina == "Análise da Inteligência":
    st.subheader("Análise da Inteligência")
    parecer = dados.get("parecer_analista_ia") or ""
    win, wdo = extrair_vies(parecer)
    c1, c2 = st.columns(2)
    with c1:
        if win:
            valor_win = html.escape(win.split(":", 1)[-1].strip())
            st.markdown(
                f'<div class="vies-card"><p class="vies-titulo">Mini Índice (WIN)</p>'
                f'<p class="vies-valor">{valor_win}</p></div>',
                unsafe_allow_html=True,
            )
    with c2:
        if wdo:
            valor_wdo = html.escape(wdo.split(":", 1)[-1].strip())
            st.markdown(
                f'<div class="vies-card"><p class="vies-titulo">Mini Dólar (WDO)</p>'
                f'<p class="vies-valor">{valor_wdo}</p></div>',
                unsafe_allow_html=True,
            )
    # Placar determinístico (regras, sem IA) ao lado do viés declarado:
    # a régua quantitativa para confrontar a opinião do modelo.
    if obter_ou_calcular is not None:
        try:
            placar = obter_ou_calcular(dados)
            cobertura_pct = round(100 * (placar.get("cobertura") or 0))
            st.markdown(
                f"**Placar determinístico** (pesos v{placar.get('versao_pesos', 1)}, "
                f"cobertura {cobertura_pct}%): "
                f"WIN **{placar.get('score_win', 0):+.0f}** ({placar.get('rotulo_win', '-')}) • "
                f"WDO **{placar.get('score_wdo', 0):+.0f}** ({placar.get('rotulo_wdo', '-')})"
            )
            if comparar_com_parecer is not None:
                comp = comparar_com_parecer(placar, parecer)
                for ativo in ("win", "wdo"):
                    info = comp.get(ativo) or {}
                    rotulo = "WIN" if ativo == "win" else "WDO"
                    if info.get("status") == "divergencia":
                        st.warning(
                            f"⚠️ Divergência no {rotulo}: placar {info.get('sinal_placar')} "
                            f"({info.get('score'):+.0f}) x IA {info.get('sinal_ia')}."
                        )
                    elif info.get("status") == "convergencia":
                        st.success(f"✅ Convergência no {rotulo}: placar e IA em {info.get('sinal_placar')}.")
        except Exception:
            pass  # placar é complementar; nunca derruba a página

    # Diagnóstico claro de falha de IA: consultar_gemini/consultar_ollama gravam
    # o erro como texto do parecer quando a chamada não levanta exceção.
    parecer_erro = bool(parecer) and ("Erro ao consultar" in parecer or parecer.startswith("[red]"))
    if parecer_erro:
        st.error(
            "Falha da IA ao gerar o parecer. Verifique a chave da API, o modelo e a conexão, "
            "e tente gerar a análise novamente."
        )

    st.divider()
    corpo = parecer
    for alvo in (win, wdo):
        if alvo:
            corpo = corpo.replace(alvo, "", 1)
    corpo = re.sub(r"^={5,}\s*", "", corpo, flags=re.M).strip()

    st.markdown(corpo)
    st.divider()
    # --- Controle de áudio: seletor de voz, preset de tom e botão na mesma linha ---
    if "voz_tts" not in st.session_state:
        st.session_state["voz_tts"] = _vozes_pt_br_disponiveis()[0]
    if "preset_tts" not in st.session_state:
        st.session_state["preset_tts"] = "Padrão Âncora"
    col_voz, col_preset, col_botao = st.columns([2, 2, 3])
    with col_voz:
        voz_escolhida = st.selectbox(
            "Voz (edge-tts)",
            _vozes_pt_br_disponiveis(),
            key="voz_tts",
        )
    with col_preset:
        preset_escolhido = st.selectbox(
            "Tom (rate/pitch)",
            list(PRESETS_TTS.keys()),
            key="preset_tts",
        )
    with col_botao:
        if st.button("🔊 Ouvir Análise em Áudio", width="stretch"):
            if not corpo:
                st.warning("Não há conteúdo de áudio para narrar.")
            else:
                tom = PRESETS_TTS[preset_escolhido]
                chave_audio = (voz_escolhida, preset_escolhido, corpo)
                if st.session_state.get("audio_chave") != chave_audio:
                    try:
                        with st.spinner("Gerando narração em áudio..."):
                            audio_bytes = gerar_audio_edge_tts(
                                corpo,
                                voz=voz_escolhida,
                                rate=tom["rate"],
                                pitch=tom["pitch"],
                            )
                    except Exception:
                        logging.exception("Falha ao gerar áudio com edge-tts")
                        st.session_state.pop("audio_bytes", None)
                        st.session_state.pop("audio_chave", None)
                        st.error("Falha ao gerar a narração em áudio.")
                        audio_bytes = None
                    if audio_bytes:
                        st.session_state["audio_bytes"] = audio_bytes
                        st.session_state["audio_chave"] = chave_audio
                audio_bytes = st.session_state.get("audio_bytes")
                if audio_bytes:
                    st.audio(audio_bytes, format="audio/mp3", autoplay=True)

    st.divider()
    with st.expander("⚙️ Editar Prompt do Analista"):
        prompt_atual = obter_prompt_analista()
        prompt_editado = st.text_area(
            "System prompt do analista (editável)",
            value=prompt_atual,
            height=260,
            key="prompt_analista_editor",
        )
        col1, col2 = st.columns(2)
        with col1:
            if st.button("Salvar Prompt", width="stretch"):
                if salvar_prompt_custom(prompt_editado):
                    st.success("Prompt salvo. Ele sera usado no parecer e no chat.")
                else:
                    st.error("Não foi possível salvar o prompt.")
        with col2:
            if st.button("Rodar IA com este Prompt", width="stretch"):
                if not salvar_prompt_custom(prompt_editado):
                    st.error("Não foi possível salvar o prompt.")
                else:
                    with st.spinner("Executando a IA com o prompt atual..."):
                        try:
                            cfg = carregar_config()
                            provedor_ia = cfg.get("provedor_ia") or "gemini"
                            gemini_api_key = cfg.get("gemini_api_key")
                            modelo_gemini = cfg.get("modelo_gemini") or "gemini-3.5-flash"
                            if not CONFIG_PATH.exists():
                                provedor_ia = "gemini"
                                modelo_gemini = "gemini-3.5-flash-lite"
                                if not gemini_api_key:
                                    try:
                                        gemini_api_key = st.secrets.get("gemini_api_key")
                                    except Exception:
                                        pass
                            if provedor_ia == "gemini" and gemini_api_key:
                                agora_brt = datetime.now(BR_TZ)
                                dados["data_hora_brasilia"] = agora_brt.strftime(
                                    "%d/%m/%Y %H:%M:%S"
                                )
                                dados["dia_semana"] = DIAS_SEMANA[agora_brt.weekday()]
                                parecer_texto, _modelo_usado = consultar_gemini(
                                    dados, gemini_api_key, modelo_gemini
                                )
                            else:
                                agora_brt = datetime.now(BR_TZ)
                                dados["data_hora_brasilia"] = agora_brt.strftime(
                                    "%d/%m/%Y %H:%M:%S"
                                )
                                dados["dia_semana"] = DIAS_SEMANA[agora_brt.weekday()]
                                modelo_ollama = obter_modelo_ollama()
                                if not modelo_ollama:
                                    raise RuntimeError(
                                        "Nenhum modelo Ollama disponível em localhost:11434"
                                    )
                                parecer_texto = consultar_ollama(dados, modelo_ollama)

                            if selecionado:
                                caminho_pano = Path(HISTORICO_DIR, selecionado)
                                dados_pano = json.loads(
                                    caminho_pano.read_text(encoding="utf-8")
                                )
                                dados_pano["parecer_analista_ia"] = parecer_texto
                                caminho_pano.write_text(
                                    json.dumps(
                                        dados_pano, indent=2, ensure_ascii=False
                                    ),
                                    encoding="utf-8",
                                )
                            st.rerun()
                        except Exception as e:
                            logging.exception("Falha ao executar a IA com o prompt atual")
                            st.error(
                                "Falha ao executar a IA. Verifique a chave da API, o modelo e a conexao, e tente novamente."
                            )

    st.divider()
    st.markdown("### 💬 Conversar com o Analista sobre o Cenário de Hoje")
    if selecionado:
        if "chat_sessoes" not in st.session_state:
            st.session_state.chat_sessoes = {}
        mensagens = st.session_state.chat_sessoes.setdefault(selecionado, [])
        for mensagem in mensagens:
            with st.chat_message(mensagem["role"]):
                st.markdown(mensagem["conteudo"])
        if pergunta := st.chat_input(
            "Pergunte algo sobre o cenário de hoje (ex: impacto do CPI no WDO, pontos de atenção no WIN)..."
        ):
            with st.chat_message("user"):
                st.markdown(pergunta)
            try:
                resposta, modelo_usado = conversar_com_analista(pergunta, dados, mensagens)
                with st.chat_message("assistant"):
                    st.markdown(resposta)
                mensagens.append({"role": "user", "conteudo": pergunta})
                mensagens.append({"role": "assistant", "conteudo": resposta})
            except Exception as erro:
                st.error(f"Erro ao consultar o analista: {erro}")
    else:
        st.info("Selecione um pano de dados na barra lateral para conversar com o analista.")

elif pagina == "Painel Executivo":
    if render_pagina_executiva is None:
        st.error("O modulo do Painel Executivo nao pode ser importado.")
        st.exception(_erro_painel_executivo)
    else:
        try:
            render_pagina_executiva(dados)
        except Exception as exc:
            logging.exception("Falha ao renderizar o Painel Executivo")
            st.error("Falha ao executar o Painel Executivo. O restante do dashboard continua funcionando.")
            st.exception(exc)

elif pagina == "Histórico":
    st.subheader("Panos salvos")
    if arquivos:
        st.dataframe(
            [
                {"Arquivo": a.name, "Data/Hora": a.stem.replace("panorama_", "").replace("_", " ")}
                for a in arquivos
            ],
            width="stretch",
            hide_index=True,
        )
    else:
        st.info("Nenhum pano salvo ainda.")

render_rodape_atrasos()
