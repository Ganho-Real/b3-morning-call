"""Helpers da pagina WIN & WDO Executivo (pages/2_WIN_WDO_Executivo.py).

Extraidos fielmente do app_web2.py. A pagina 2 chamava estas funcoes sem
defini-las nem importa-las (NameError ao abrir), e importar do app_web2 nao
funciona: ele e um app standalone que executa st.set_page_config e a UI
inteira no top-level ao ser importado. Este modulo nao executa nada ao ser
importado, so define constantes e funcoes.
"""

import asyncio
import html
import math
import os
import re
import tempfile
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import edge_tts
import plotly.graph_objects as go
import requests
import streamlit as st

from ag_cal_eco import _url_seguro

BR_TZ = ZoneInfo("America/Sao_Paulo")
COR_LARANJA = "#F97316"
COR_AZUL = "#38BDF8"
COR_VERDE = "#10B981"
COR_VERMELHO = "#EF4444"
COR_AMARELO = "#F59E0B"
COR_ROXO = "#A855F7"
COR_CINZA = "#94A3B8"
ATIVOS_B3_WIN = [
    ("Vale (ADR NYSE)", "VALE"),
    ("Petrobras (ADR NYSE)", "PBR"),
    ("S&P 500 Futuro", "S&P 500"),
    ("EWZ (ETF Brasil EUA)", "EWZ"),
    ("Petróleo Brent", "Brent"),
]


def _html(bloco):
    return "\n".join(linha.lstrip() for linha in bloco.splitlines())


def _fmt_num(valor, formato=",.2f", prefixo="", sufixo="", fallback="N/D"):
    if valor is None:
        return fallback
    try:
        n = float(valor)
        if math.isnan(n) or math.isinf(n):
            return fallback
    except (TypeError, ValueError):
        return fallback
    return f"{prefixo}{format(n, formato)}{sufixo}"


def aplicar_css_executivo():
    """CSS do visual executivo, que so existia no top-level do app_web2.py."""
    st.markdown(
        _html("""
        <style>
        .stApp { background-color: #080C14; color: #E2E8F0; }
        .block-container {
            padding-top: 0.55rem !important;
            padding-bottom: 0.65rem !important;
            padding-left: 0.9rem !important;
            padding-right: 0.9rem !important;
            max-width: 100% !important;
        }
        [data-testid="stSidebar"] { background-color: #0B101B; border-right: 1px solid #1E293B; }
        [data-testid="stSidebar"] [data-baseweb="radio"] label {
            background: #0F172A !important;
            border: 1px solid #1E293B !important;
            border-radius: 7px !important;
            padding: 6px 10px !important;
            color: #94A3B8 !important;
            font-size: 14px !important;
            font-weight: 600 !important;
            width: 100% !important;
        }
        [data-testid="stSidebar"] [data-baseweb="radio"] label:has(input:checked) {
            background: #F97316 !important;
            border-color: #F97316 !important;
            color: #FFFFFF !important;
            font-weight: 700 !important;
        }
        [data-testid="stSidebar"] [data-baseweb="radio"] label > div:first-child { display: none !important; }
        .topo-exec {
            background: #0F172A;
            border: 1px solid #1E293B;
            border-radius: 8px;
            padding: 7px 12px;
            margin-bottom: 7px;
            display: flex;
            justify-content: space-between;
            align-items: center;
        }
        .kpi-card {
            background: #0F172A;
            border: 1px solid #1E293B;
            border-radius: 8px;
            padding: 8px 10px;
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 8px;
            overflow: hidden;
            min-height: 76px;
        }
        .kpi-lbl {
            font-size: 11px;
            font-weight: 700;
            text-transform: uppercase;
            color: #94A3B8;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
            margin: 0 0 2px 0;
        }
        .kpi-val {
            font-size: 17px;
            font-weight: 800;
            color: #F8FAFC;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
            margin: 0 0 2px 0;
            line-height: 1.15;
        }
        .kpi-var { font-size: 12px; font-weight: 700; white-space: nowrap; margin: 0; }
        .box-header {
            background: #0F172A;
            border: 1px solid #1E293B;
            border-bottom: none;
            border-top-left-radius: 9px;
            border-top-right-radius: 9px;
            padding: 8px 12px 5px 12px;
            margin-top: 8px;
        }
        .box-titulo {
            font-size: 12px;
            font-weight: 800;
            letter-spacing: 0.05em;
            text-transform: uppercase;
            color: #F8FAFC;
            margin: 0;
        }
        .box-sub { font-size: 11px; color: #64748B; margin: 1px 0 0 0; }
        .alerta-box {
            background: #111827;
            border: 1px solid #1E293B;
            border-left-width: 3.5px;
            border-radius: 6px;
            padding: 5px 8px;
            margin-bottom: 5px;
            font-size: 12px;
            line-height: 1.35;
        }
        .cripto-box {
            background: #0F172A;
            border: 1px solid #1E293B;
            border-radius: 7px;
            padding: 6px 9px;
            margin-top: 4px;
        }
        /* Equaliza altura dos controles de áudio na página Análise do Gemini */
        [data-baseweb="select"] > div {
            min-height: 56px !important;
            height: 56px !important;
        }
        .stButton > button {
            min-height: 56px !important;
            height: 56px !important;
        }

        /* Caixa de chat do assistente na barra lateral (rolagem interna, nao empurra a pagina) */
        .chat-historico {
            max-height: 300px;
            overflow-y: auto;
            border: 1px solid #1E293B;
            border-radius: 8px;
            padding: 8px;
            background: #0B101B;
            margin-bottom: 8px;
            display: flex;
            flex-direction: column;
            gap: 8px;
        }
        .chat-msg {
            max-width: 90%;
            padding: 6px 10px;
            border-radius: 10px;
            line-height: 1.4;
            font-size: 13px;
            white-space: pre-wrap;
        }
        .chat-msg.user {
            align-self: flex-end;
            background: #1E293B;
            color: #F8FAFC;
            margin-left: auto;
        }
        .chat-msg.assistant {
            align-self: flex-start;
            background: #0F172A;
            color: #E2E8F0;
            border: 1px solid #1E293B;
        }
        </style>
        """),
        unsafe_allow_html=True,
    )


def _pascoa(ano):
    a = ano % 19
    b, c = ano // 100, ano % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    dia = ((h + l - 7 * m + 114) % 31) + 1
    return date(ano, mes, dia)


def status_pregao():
    agora = datetime.now(BR_TZ)
    if agora.weekday() >= 5:
        return "FECHADO / FIM DE SEMANA"
    pascoa = _pascoa(agora.year)
    feriados = {
        (1, 1), (21, 4), (7, 9), (12, 10), (2, 11), (15, 11), (25, 12)
    }
    moveis = {
        pascoa - timedelta(days=48),
        pascoa - timedelta(days=47),
        pascoa - timedelta(days=2),
        pascoa + timedelta(days=60),
    }
    if (agora.day, agora.month) in feriados or agora.date() in moveis:
        return "FECHADO (FERIADO)"
    inicio = agora.replace(hour=9, minute=0, second=0, microsecond=0)
    fim = agora.replace(hour=18, minute=25, second=0, microsecond=0)
    return "Pregão Aberto" if inicio <= agora <= fim else "Pré-Abertura / Fechado"


def _chart_rapido(ticker):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?interval=1d&range=2d"
    if not _url_seguro(url):
        return None
    try:
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=4)
        r.raise_for_status()
        meta = r.json()["chart"]["result"][0]["meta"]
        preco = meta.get("regularMarketPrice")
        ant = meta.get("chartPreviousClose")
        if preco is None:
            return None
        var = round(((float(preco) - float(ant)) / float(ant)) * 100.0, 2) if ant else None
        return {
            "ultimo_preco": round(float(preco), 2),
            "variacao_percentual": var,
            "atualizado_brt": datetime.now(BR_TZ).strftime("%H:%M:%S") + " BRT",
        }
    except Exception:
        return None


@st.cache_data(ttl=60)
def buscar_criptos():
    agora_str = datetime.now(BR_TZ).strftime("%H:%M:%S") + " BRT"
    pares = [
        ("BTC-USD", "BTCUSDT", "Bitcoin", "BTC"),
        ("ETH-USD", "ETHUSDT", "Ethereum", "ETH"),
        ("SOL-USD", "SOLUSDT", "Solana", "SOL"),
        ("BNB-USD", "BNBUSDT", "BNB", "BNB"),
    ]
    saida = []
    for yf_s, bin_s, nome, sig in pares:
        d = _chart_rapido(yf_s)
        if d is None:
            url = f"https://api.binance.com/api/v3/ticker/24hr?symbol={bin_s}"
            if _url_seguro(url):
                try:
                    js = requests.get(url, timeout=4).json()
                    d = {
                        "ultimo_preco": round(float(js["lastPrice"]), 2),
                        "variacao_percentual": round(float(js.get("priceChangePercent") or 0.0), 2),
                        "atualizado_brt": agora_str,
                    }
                except Exception:
                    d = {"ultimo_preco": None, "variacao_percentual": None, "atualizado_brt": agora_str}
            else:
                d = {"ultimo_preco": None, "variacao_percentual": None, "atualizado_brt": agora_str}
        d["nome"] = nome
        d["simbolo"] = sig
        saida.append(d)
    return saida


_LETRAS_MES_B3 = {1: "F", 2: "G", 3: "H", 4: "J", 5: "K", 6: "M",
                  7: "N", 8: "Q", 9: "U", 10: "V", 11: "X", 12: "Z"}


def _contratos_candidatos(prefixo, hoje=None):
    """Contratos futuros candidatos a vigente: o do mes e os seguintes.

    WIN vence nos meses pares; WDO, todo mes (o vigente e o do mes
    seguinte). Em vez de cravar a regra de rolagem, devolvemos os
    candidatos e quem chama escolhe o de maior volume na B3.
    """
    hoje = hoje or datetime.now(BR_TZ).date()
    meses = (2, 4, 6, 8, 10, 12) if prefixo == "WIN" else tuple(range(1, 13))
    candidatos = []
    ano, mes = hoje.year, hoje.month
    while len(candidatos) < 3:
        if mes in meses:
            candidatos.append(f"{prefixo}{_LETRAS_MES_B3[mes]}{ano % 100:02d}")
        mes += 1
        if mes > 12:
            mes, ano = 1, ano + 1
    return candidatos


def _cotacao_b3(simbolo):
    """Cotacao de um instrumento direto da B3 (cotacao.b3.com.br)."""
    url = f"https://cotacao.b3.com.br/mds/api/v1/instrumentQuotation/{simbolo}"
    if not _url_seguro(url):
        return None
    try:
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=4)
        r.raise_for_status()
        js = r.json()
        trad = (js.get("Trad") or [None])[0]
        if not trad:
            return None
        qtn = trad["scty"]["SctyQtn"]
        preco = qtn.get("curPrc")
        if preco is None:
            return None
        var = qtn.get("prcFlcn")
        return {
            "simbolo": simbolo,
            "ultimo_preco": float(preco),
            "variacao_percentual": round(float(var), 2) if var is not None else None,
            "volume": trad.get("ttlQty") or 0,
            "atualizado_brt": (js.get("Msg") or {}).get("dtTm", ""),
        }
    except Exception:
        return None


@st.cache_data(ttl=30)
def buscar_win_wdo_b3():
    """WIN e WDO vigentes direto da B3 (fonte brasileira, sem Yahoo).

    Para cada um, consulta os contratos candidatos e fica com o de
    maior volume negociado no dia, que e o vigente de verdade.
    """
    saida = {}
    for chave, prefixo in (("win", "WIN"), ("wdo", "WDO")):
        cotacoes = [c for c in (_cotacao_b3(s) for s in _contratos_candidatos(prefixo)) if c]
        saida[chave] = max(cotacoes, key=lambda c: c["volume"]) if cotacoes else None
    return saida


def render_rodape_atrasos():
    """Rodape com a fonte e o atraso de cada grupo de ativos do dashboard.

    Dado gratuito de bolsa quase sempre tem delay (a bolsa vende o tempo
    real); o rodape deixa isso explicito para ninguem operar no tick
    achando que o numero e do segundo atual.
    """
    st.divider()
    st.caption(
        "Fontes e atrasos das cotações — WIN/WDO e Ibovespa: B3, atraso até 15 min • "
        "Futuros EUA (S&P, Nasdaq, Russell): Yahoo/CME, 10 min • VIX: Yahoo/Cboe, 15 min • "
        "WTI e Ouro: Yahoo/NYMEX-COMEX, 30 min • Brent: Yahoo/ICE, 10–30 min • "
        "Ásia e Europa (Nikkei, Xangai, DAX, FTSE, Euro Stoxx, Hang Seng): Yahoo, 15–30 min • "
        "ADRs Vale/Petrobras e EWZ (NYSE): Yahoo, tempo real no pregão americano "
        "(fora dele, vale o fechamento anterior) • Câmbio (USD/MXN, USD/ZAR, USD/BRL): "
        "tempo real • Cripto (BTC, ETH, SOL, BNB): Binance, tempo real. "
        "Os valores do pano são uma foto do momento da coleta; só os cards ao vivo "
        "e a barra de criptos se atualizam sozinhos. Não use para execução de ordens."
    )


def achar(dados, nome):
    for mapa in (dados or {}).get("cotacoes", {}).values():
        if nome in mapa:
            return mapa[nome]
    return None


def limpar_estrelas(s):
    s = re.sub(r"\[.*?\]", "", s or "")
    return s.replace("***", "Alto").replace("**", "Médio").replace("*", "Baixo").strip() or "-"


def _svg_anel(var_num, cor):
    pct = max(14.0, min(95.0, abs(float(var_num or 0.0)) * 22.0)) if var_num is not None else 20.0
    r = 28
    circ = 2 * math.pi * r
    dash = (pct / 100.0) * circ
    txt = f"{abs(var_num):.1f}%" if var_num is not None else "N/D"
    return (
        f'<svg width="72" height="72" viewBox="0 0 72 72" style="flex-shrink:0;">'
        f'<circle cx="36" cy="36" r="{r}" fill="none" stroke="#1E293B" stroke-width="7"/>'
        f'<circle cx="36" cy="36" r="{r}" fill="none" stroke="{cor}" stroke-width="7" '
        f'stroke-dasharray="{dash:.1f} {circ:.1f}" transform="rotate(-90 36 36)"/>'
        f'<text x="36" y="40" text-anchor="middle" fill="#F8FAFC" font-size="12.5" font-weight="800">{html.escape(txt)}</text>'
        f'</svg>'
    )


def _render_kpi(titulo, preco_txt, var_num, detalhe=""):
    var_txt = _fmt_num(var_num, "+.2f", "", "%") if var_num is not None else "Sem var."
    if detalhe:
        var_txt = f"{var_txt} • {detalhe}"
    if var_num is not None and var_num > 0:
        cor, seta = COR_VERDE, "↑"
    elif var_num is not None and var_num < 0:
        cor, seta = COR_VERMELHO, "↓"
    else:
        cor, seta = COR_CINZA, "•"
    st.markdown(
        _html(f"""
        <div class="kpi-card">
            <div style="min-width:0;flex:1;overflow:hidden;">
                <p class="kpi-lbl">{html.escape(titulo)}</p>
                <p class="kpi-val">{html.escape(preco_txt)}</p>
                <p class="kpi-var" style="color:{cor};">{seta} {html.escape(var_txt)}</p>
            </div>
            {_svg_anel(var_num, cor)}
        </div>
        """),
        unsafe_allow_html=True,
    )


def _box_topo(titulo, subtitulo):
    st.markdown(
        _html(f"""
        <div class="box-header">
            <p class="box-titulo">{html.escape(titulo)}</p>
            <p class="box-sub">{html.escape(subtitulo)}</p>
        </div>
        """),
        unsafe_allow_html=True,
    )


def _fig_box1_win_wdo(dados):
    pares = [
        ("EWZ (ETF Brasil EUA)", "Índice DXY (Dólar Global)", "EWZ / DXY"),
        ("Vale (ADR NYSE)", "Dólar vs Peso Mexicano", "VALE / MXN"),
        ("Petrobras (ADR NYSE)", "Dólar vs Rand Sul-Africano", "PBR / ZAR"),
        ("S&P 500 Futuro", "US 10Y (Treasury EUA)", "S&P / 10Y"),
        ("Nasdaq 100 Futuro", "Petróleo WTI", "NDX / WTI"),
    ]
    eixo, v_win, v_wdo = [], [], []
    for nw, nd, rot in pares:
        iw, id_ = achar(dados, nw), achar(dados, nd)
        pw = iw.get("variacao_percentual") if iw else None
        pd_ = id_.get("variacao_percentual") if id_ else None
        if pw is not None or pd_ is not None:
            eixo.append(rot)
            v_win.append(float(pw or 0.0))
            v_wdo.append(float(pd_ or 0.0))

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=eixo, y=v_win, mode="lines+markers", name="WIN / Risco (%)",
            line=dict(color=COR_LARANJA, width=2.5), marker=dict(size=6, color=COR_LARANJA),
            fill="tozeroy", fillcolor="rgba(249, 115, 22, 0.14)",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=eixo, y=v_wdo, mode="lines+markers", name="WDO / Dólar (%)",
            line=dict(color=COR_AZUL, width=2.2), marker=dict(size=6, color=COR_AZUL),
            fill="tozeroy", fillcolor="rgba(56, 189, 248, 0.08)",
        )
    )
    fig.update_layout(
        template="plotly_dark", paper_bgcolor="#0F172A", plot_bgcolor="#0F172A",
        font=dict(color="#E2E8F0", size=10), height=235,
        margin=dict(l=6, r=6, t=18, b=4), legend=dict(orientation="h", y=1.15, x=0),
        xaxis=dict(gridcolor="#1E293B"),
        yaxis=dict(title="%", gridcolor="#1E293B", zeroline=True, zerolinecolor="#475569"),
    )
    return fig


def _fig_box2_b3_barras(dados):
    rotulos, vals = [], []
    for chave, rot in ATIVOS_B3_WIN:
        info = achar(dados, chave)
        if info is not None:
            rotulos.append(rot)
            vals.append(float(info.get("variacao_percentual") or 0.0))
    cores = [COR_LARANJA, COR_AZUL, COR_VERDE, COR_ROXO, COR_AMARELO][: len(rotulos)]
    fig = go.Figure(
        go.Bar(x=rotulos, y=vals, marker_color=cores, text=[f"{v:+.2f}%" for v in vals], textposition="outside")
    )
    fig.update_layout(
        template="plotly_dark", paper_bgcolor="#0F172A", plot_bgcolor="#0F172A",
        font=dict(color="#E2E8F0", size=10), height=235,
        margin=dict(l=6, r=6, t=18, b=4), xaxis=dict(gridcolor="#1E293B"),
        yaxis=dict(title="%", gridcolor="#1E293B", zeroline=True, zerolinecolor="#475569"),
    )
    return fig


def _render_box3_sentimento(dados):
    todos = [
        (nome, float(v["variacao_percentual"]))
        for mapa in (dados or {}).get("cotacoes", {}).values()
        for nome, v in mapa.items()
        if v.get("variacao_percentual") is not None
    ]
    altas = sum(1 for _, v in todos if v > 0.05)
    baixas = sum(1 for _, v in todos if v < -0.05)
    neutros = max(0, len(todos) - altas - baixas)
    total = max(1, len(todos))
    p_alta = round((altas / total) * 100.0, 1)
    p_neu = round((neutros / total) * 100.0, 1)
    p_baixa = round(max(0.0, 100.0 - p_alta - p_neu), 1)

    top_vetores = sorted(todos, key=lambda x: abs(x[1]), reverse=True)[:4]
    max_abs = max([abs(x[1]) for x in top_vetores] + [1.0])
    barra_seg = "".join(
        f"<div style='width:{max(8.0, (abs(v) / max_abs) * 35.0):.1f}%;background:{c};height:8px;border-radius:3px;'></div>"
        for (_n, v), c in zip(top_vetores, [COR_LARANJA, COR_AZUL, COR_ROXO, COR_VERDE])
    )
    linhas_vet = "".join(
        f"<div style='display:flex;justify-content:space-between;font-size:11px;padding:2px 0;border-bottom:1px solid #1E293B;'>"
        f"<span><strong>{html.escape(n[:22])}</strong></span>"
        f"<span style='color:{COR_VERDE if v > 0 else (COR_VERMELHO if v < 0 else COR_CINZA)};font-weight:700;'>{v:+.2f}%</span></div>"
        for n, v in top_vetores
    )
    st.markdown(
        _html(f"""
        <div style="display:flex;gap:4px;margin-bottom:6px;">{barra_seg}</div>
        <div style="margin-bottom:8px;">{linhas_vet}</div>
        <div style="font-size:10px;font-weight:800;color:#94A3B8;margin-bottom:4px;">SENTIMENTO DO MERCADO</div>
        <div style="display:flex;width:100%;height:10px;border-radius:5px;overflow:hidden;background:#1E293B;margin-bottom:5px;">
            <div style="width:{p_alta}%;background:{COR_VERDE};"></div>
            <div style="width:{p_neu}%;background:{COR_AMARELO};"></div>
            <div style="width:{p_baixa}%;background:{COR_VERMELHO};"></div>
        </div>
        <div style="display:flex;justify-content:space-between;font-size:10.5px;font-weight:700;">
            <span style="color:{COR_VERDE};">● Alta {p_alta:.1f}%</span>
            <span style="color:{COR_AMARELO};">● Neutro {p_neu:.1f}%</span>
            <span style="color:{COR_VERMELHO};">● Baixa {p_baixa:.1f}%</span>
        </div>
        """),
        unsafe_allow_html=True,
    )


def _render_box4_mundo_em_alta(dados):
    altas = []
    for cat, mapa in (dados or {}).get("cotacoes", {}).items():
        for nome, v in mapa.items():
            var = v.get("variacao_percentual")
            if var is not None and float(var) > 0:
                altas.append({
                    "Ativo": nome[:24],
                    "Região": cat.split()[0],
                    "Preço": _fmt_num(v.get("ultimo_preco"), ",.2f"),
                    "Alta": f"+{float(var):.2f}%",
                    "_v": float(var),
                })
    altas.sort(key=lambda x: x["_v"], reverse=True)
    if altas:
        st.dataframe(
            [{k: v for k, v in r.items() if k != "_v"} for r in altas[:6]],
            width="stretch", hide_index=True, height=225,
        )
    else:
        st.info("Nenhum ativo em alta no pano atual.")


def _render_box5_vetores_macro(dados):
    alvos = [
        ("S&P 500 Futuro", "S&P 500", COR_LARANJA),
        ("US 10Y (Treasury EUA)", "US 10Y", COR_AZUL),
        ("Índice DXY (Dólar Global)", "DXY", COR_AMARELO),
        ("Petróleo Brent", "Brent", COR_ROXO),
        ("EWZ (ETF Brasil EUA)", "EWZ", COR_VERDE),
    ]
    itens = [(rot, float((achar(dados, chave) or {}).get("variacao_percentual") or 0.0), cor) for chave, rot, cor in alvos]
    max_abs = max([abs(x[1]) for x in itens] + [0.5])
    html_itens = "".join(
        f"<div style='margin-bottom:7px;'>"
        f"<div style='display:flex;justify-content:space-between;font-size:11px;margin-bottom:2px;'>"
        f"<span><strong>{html.escape(rot)}</strong></span>"
        f"<span style='color:{COR_VERDE if var > 0 else (COR_VERMELHO if var < 0 else COR_CINZA)};font-weight:700;'>{var:+.2f}%</span></div>"
        f"<div style='width:100%;height:7px;background:#1E293B;border-radius:4px;overflow:hidden;'>"
        f"<div style='width:{max(12.0, min(100.0, (abs(var) / max_abs) * 100.0)):.1f}%;height:100%;background:{cor};'></div></div></div>"
        for rot, var, cor in itens
    )
    st.markdown(_html(html_itens), unsafe_allow_html=True)


def _render_box6_alertas(dados, limite=4):
    noticias = (dados or {}).get("noticias_rastreadas") or []
    if not noticias:
        st.info("Sem alertas de notícias no pano atual.")
        return
    for n in noticias[:limite]:
        tit = html.escape((n.get("titulo") or "")[:78])
        fnt = html.escape(n.get("fonte") or "")
        score = int(n.get("score_win_wdo") or 0)
        cats = n.get("categorias") or []
        if score >= 12 or "fiscal_congresso" in cats:
            icone, cor_b, tag = "🚨", COR_VERMELHO, "CRÍTICO"
        elif score >= 6 or "juros_inflacao" in cats:
            icone, cor_b, tag = "⚠️", COR_AMARELO, "MACRO"
        elif "fluxo_geopolitica" in cats or "commodities_b3" in cats:
            icone, cor_b, tag = "📈", COR_AZUL, "FLUXO"
        else:
            icone, cor_b, tag = "ℹ️", COR_VERDE, "INFO"
        st.markdown(
            _html(f"""
            <div class="alerta-box" style="border-left-color:{cor_b};">
                <div style="font-weight:800;color:{cor_b};font-size:10px;">
                    {icone} {tag} • Score {score} <span style="color:#64748B;font-weight:500;">• {fnt}</span>
                </div>
                <div style="color:#F8FAFC;">{tit}</div>
            </div>
            """),
            unsafe_allow_html=True,
        )


def _render_barra_criptos():
    criptos = buscar_criptos()
    _box_topo("CRIPTOMOEDAS PRINCIPAIS (24/7)", "Monitoramento contínuo BTC, ETH, SOL e BNB")
    cols = st.columns(len(criptos), gap="small")
    for col, c in zip(cols, criptos):
        var = c.get("variacao_percentual")
        cor = COR_VERDE if (var is not None and var > 0) else (COR_VERMELHO if (var is not None and var < 0) else COR_CINZA)
        with col:
            st.markdown(
                _html(f"""
                <div class="cripto-box">
                    <div style="font-size:10.5px;font-weight:700;color:#94A3B8;">{html.escape(c["nome"])} ({html.escape(c["simbolo"])})</div>
                    <div style="font-size:15px;font-weight:800;color:#F8FAFC;margin:1px 0;">{html.escape(_fmt_num(c.get("ultimo_preco"), ",.2f", "$ ", ""))}</div>
                    <div style="font-size:11px;font-weight:700;color:{cor};">{html.escape(_fmt_num(var, "+.2f", "", "%") if var is not None else "N/D")}</div>
                </div>
                """),
                unsafe_allow_html=True,
            )


def _gerar_audio(texto, voz, rate, pitch):
    limpo = re.sub(r"\s+", " ", re.sub(r"[*#=]+", " ", texto or "")).strip()
    if not limpo:
        return b""
    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
        caminho = tmp.name
    try:
        async def _run():
            await edge_tts.Communicate(limpo, voice=voz, rate=rate, pitch=pitch).save(caminho)
        asyncio.run(_run())
        with open(caminho, "rb") as f:
            return f.read()
    finally:
        try:
            os.unlink(caminho)
        except Exception:
            pass
