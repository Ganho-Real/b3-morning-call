"""Pagina executiva dark mode (WIN/WDO e B3) para o dashboard Streamlit.

Gera KPIs, linha de tendencia, donut com breakdown lateral, barras horizontais
e tabela comparativa de drivers WIN/WDO a partir do pano salvo por
morning_call_ai.py. Nao consome rede e nao altera morning_call_ai.py nem
ag_cal_eco.py. Qualquer falha de runtime e tratada pelo chamador (app_web.py).
"""
from __future__ import annotations

import html
import math
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

# --- Garante que importes da raiz do repositorio funcionem localmente e no
# --- Streamlit Cloud, independentemente do diretorio de trabalho atual.
_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import plotly.graph_objects as go  # noqa: E402
import streamlit as st  # noqa: E402

from morning_call_ai import DIAS_SEMANA, data_por_extenso  # noqa: E402

BR_TZ = ZoneInfo("America/Sao_Paulo")

COR_ALTA = "#10B981"      # verde esmeralda (alta)
COR_BAIXA = "#EF4444"     # vermelho coral (baixa)
COR_NEUTRO = "#94A3B8"    # cinza (sem dado / lateral)
COR_LINHA = "#3987e5"     # azul da serie de tendencia
COR_FUNDO = "#0b0f19"     # fundo dark dos graficos

# Indicadores exibidos nos cartoes superiores e na linha de tendencia.
INDICADORES_KPI = [
    ("S&P 500 Futuro", "S&P 500", "pts"),
    ("Nasdaq 100 Futuro", "Nasdaq 100", "pts"),
    ("Índice DXY (Dólar Global)", "DXY", ""),
    ("US 10Y (Treasury EUA)", "Treasury 10Y", ""),
    ("Índice VIX (Medo)", "VIX", "pts"),
    ("Bitcoin (USD)", "BTC-USD", ""),
]

# Drivers com correcao direta para o viés de WIN e/ou WDO.
DRIVERS_WIN_WDO = [
    ("S&P 500 Futuro", "S&P 500", "WIN"),
    ("EWZ (ETF Brasil EUA)", "EWZ (ADRs BR)", "WIN"),
    ("Vale (ADR NYSE)", "Vale", "WIN"),
    ("Petrobras (ADR NYSE)", "Petrobras", "WIN"),
    ("Índice DXY (Dólar Global)", "DXY", "WDO"),
    ("US 10Y (Treasury EUA)", "US 10Y", "WDO"),
    ("Dólar vs Peso Mexicano", "USDMXN", "WDO"),
    ("Dólar vs Rand Sul-Africano", "USDZAR", "WDO"),
    ("Índice VIX (Medo)", "VIX", "WIN / WDO"),
    ("Bitcoin (USD)", "BTC", "WIN / WDO"),
]


def _html(bloco):
    """Remove espaco inicial de cada linha do HTML para nao virar bloco de codigo Markdown."""
    return "\n".join(linha.lstrip() for linha in bloco.splitlines())


def _fmt_valor(valor, formato=",.2f", prefixo="", sufixo="", fallback="N/D"):
    """Formata numero com seguranca contra None/NaN; nunca lança TypeError."""
    if valor is None:
        return fallback
    try:
        if isinstance(valor, float) and math.isnan(valor):
            return fallback
    except TypeError:
        return fallback
    return f"{prefixo}{format(float(valor), formato)}{sufixo}"


def _numero(valor, fallback=0.0):
    """Converte para float com fallback; usado em calculos e graficos."""
    try:
        if valor is None:
            return fallback
        v = float(valor)
        if math.isnan(v):
            return fallback
        return v
    except (TypeError, ValueError):
        return fallback


def _hora_brasilia():
    """Sempre horario de Sao Paulo (ZoneInfo), nunca datetime.now() cru."""
    return datetime.now(BR_TZ)


def _buscar_cotacao(dados, nome):
    """Localiza uma cotacao pelo nome em qualquer categoria do pano."""
    for itens in (dados or {}).get("cotacoes", {}).values():
        if nome in itens:
            return itens[nome]
    return None


def _sinal(variacao):
    """Classifica Alta / Baixa / Lateral a partir da variacao percentual."""
    if variacao is None:
        return "Sem dado", COR_NEUTRO
    if variacao > 0.05:
        return "Alta", COR_ALTA
    if variacao < -0.05:
        return "Baixa", COR_BAIXA
    return "Lateral", COR_NEUTRO


def render_kpis(dados):
    """Cartoes superiores com indicadores/metricas (dark mode)."""
    cols = st.columns(len(INDICADORES_KPI))
    for col, (nome, rotulo, sufixo) in zip(cols, INDICADORES_KPI):
        v = _buscar_cotacao(dados, nome)
        with col:
            if v:
                preco = _numero(v.get("ultimo_preco"))
                variacao = v.get("variacao_percentual")
                delta = _fmt_valor(variacao, "+.2f", "", "%") if variacao is not None else None
                st.metric(rotulo, _fmt_valor(preco, ",.2f", "", sufixo), delta=delta)
            else:
                st.metric(rotulo, "N/D")


def fig_tendencia(dados):
    """Linha de tendencia: variacao % dos indicadores-chave (snapshot do pano, sem rede)."""
    labels = []
    valores = []
    cores = []
    for nome, _rotulo, _sufixo in INDICADORES_KPI:
        v = _buscar_cotacao(dados, nome)
        variacao = _numero(v.get("variacao_percentual") if v else None, fallback=None)
        labels.append(nome)
        if variacao is None:
            valores.append(None)
            cores.append(COR_NEUTRO)
        else:
            valores.append(variacao)
            cores.append(COR_ALTA if variacao > 0 else COR_BAIXA)

    fig = go.Figure(
        go.Scatter(
            x=labels,
            y=valores,
            mode="lines+markers",
            line=dict(color=COR_LINHA, width=2),
            marker=dict(size=9, color=cores, line=dict(width=1, color=COR_FUNDO)),
            text=[("N/D" if v is None else f"{v:+.2f}%") for v in valores],
            textposition="top center",
            textfont=dict(color="#f0efec", size=11),
            hovertemplate="%{x}: %{y}<extra></extra>",
        )
    )
    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor=COR_FUNDO,
        plot_bgcolor=COR_FUNDO,
        font=dict(color="#f0efec", size=12),
        margin=dict(l=10, r=10, t=40, b=40),
        height=360,
        showlegend=False,
        title=dict(text="Tendencia do dia — variacao % dos indicadores-chave", x=0.02),
        xaxis=dict(gridcolor="#2c2c2a", tickangle=15),
        yaxis=dict(gridcolor="#2c2c2a", title="Variacao %", ticksuffix="%"),
    )
    return fig


def fig_donut_situacao(dados):
    """Donut com a situacao dos ativos (alta / baixa / sem dado)."""
    alta = baixa = sem_dado = 0
    lista_alta = []
    lista_baixa = []
    lista_sem = []
    for itens in (dados or {}).get("cotacoes", {}).values():
        for nome, v in itens.items():
            preco = v.get("ultimo_preco")
            variacao = v.get("variacao_percentual")
            if preco is None or variacao is None:
                sem_dado += 1
                lista_sem.append(nome)
            elif variacao > 0:
                alta += 1
                lista_alta.append((nome, variacao))
            else:
                baixa += 1
                lista_baixa.append((nome, variacao))

    fig = go.Figure(
        go.Pie(
            labels=["Alta", "Baixa", "Sem dado"],
            values=[alta, baixa, sem_dado],
            hole=0.55,
            marker_colors=[COR_ALTA, COR_BAIXA, COR_NEUTRO],
            textinfo="label+percent+value",
            hovertemplate="%{label}: %{value} ativos<extra></extra>",
        )
    )
    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor=COR_FUNDO,
        plot_bgcolor=COR_FUNDO,
        font=dict(color="#f0efec", size=12),
        margin=dict(l=10, r=10, t=40, b=10),
        height=360,
        showlegend=False,
        title=dict(text="Situacao dos ativos monitorados", x=0.02),
        annotations=[dict(text=f"{alta + baixa + sem_dado}", x=0.5, y=0.5, font_size=20, showarrow=False)],
    )
    return fig, {"alta": lista_alta, "baixa": lista_baixa, "sem": lista_sem}


def fig_barras_drivers(dados):
    """Barras horizontais com a variacao dos drivers WIN/WDO."""
    rows = []
    for nome, rotulo, lado in DRIVERS_WIN_WDO:
        v = _buscar_cotacao(dados, nome)
        variacao = _numero(v.get("variacao_percentual") if v else None, fallback=None)
        preco = _numero(v.get("ultimo_preco") if v else None, fallback=None)
        rows.append({"rotulo": rotulo, "lado": lado, "variacao": variacao, "preco": preco, "nome": nome})
    rows.sort(key=lambda r: (r["variacao"] is None, r["variacao"] or -999))

    fig = go.Figure(
        go.Bar(
            x=[r["variacao"] if r["variacao"] is not None else 0 for r in rows],
            y=[r["rotulo"] for r in rows],
            orientation="h",
            marker_color=[COR_ALTA if (r["variacao"] or 0) > 0 else COR_BAIXA for r in rows],
            text=[("N/D" if r["variacao"] is None else f"{r['variacao']:+.2f}%") for r in rows],
            textposition="outside",
            textfont=dict(color="#f0efec", size=11),
            hovertemplate="%{y}: %{x}<extra></extra>",
        )
    )
    min_val = min([(r["variacao"] or 0) for r in rows])
    max_val = max([(r["variacao"] or 0) for r in rows])
    if min_val == max_val:
        min_val -= 1
        max_val += 1
    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor=COR_FUNDO,
        plot_bgcolor=COR_FUNDO,
        font=dict(color="#f0efec", size=12),
        margin=dict(l=10, r=10, t=40, b=40),
        height=420,
        showlegend=False,
        uniformtext_minsize=11,
        uniformtext_mode="hide",
        title=dict(text="Drivers WIN/WDO — variacao do dia (%)", x=0.02),
        xaxis=dict(
            gridcolor="#2c2c2a",
            zerolinecolor="#64748b",
            title="Variacao %",
            ticksuffix="%",
            range=[min_val * 1.25 if min_val < 0 else min_val * 0.75,
                   max_val * 1.35 if max_val > 0 else max_val * 1.25],
        ),
        yaxis=dict(autorange="reversed", gridcolor="#2c2c2a"),
    )
    return fig, rows


def tabela_drivers(dados):
    """Tabela comparativa de drivers WIN/WDO."""
    linhas = []
    for nome, rotulo, lado in DRIVERS_WIN_WDO:
        v = _buscar_cotacao(dados, nome)
        preco = _fmt_valor(v.get("ultimo_preco") if v else None, ",.2f", "", "")
        variacao = v.get("variacao_percentual") if v else None
        variacao_txt = _fmt_valor(variacao, "+.2f", "", "%") if variacao is not None else "N/D"
        sinal, _cor = _sinal(variacao)
        linhas.append(
            {
                "Driver": rotulo,
                "Ativo": nome,
                "Lado": lado,
                "Ultimo preco": preco,
                "Variacao": variacao_txt,
                "Sinal": sinal,
            }
        )
    return linhas


def _bloco_breakdown(grupos):
    """HTML do breakdown lateral (lista de ativos por situacao)."""
    def lista(itens, classe):
        if not itens:
            return f"<li class='{classe}'>—</li>"
        return "".join(
            f"<li class='{classe}'>{html.escape(nome)} ({var:+.2f}%)</li>" for nome, var in itens
        )

    return _html(f"""
    <div class="breakdown">
      <p class="breakdown-titulo">Alta ({len(grupos['alta'])})</p>
      <ul>{lista(grupos['alta'], 'alta')}</ul>
      <p class="breakdown-titulo">Baixa ({len(grupos['baixa'])})</p>
      <ul>{lista(grupos['baixa'], 'baixa')}</ul>
      <p class="breakdown-titulo">Sem dado ({len(grupos['sem'])})</p>
      <ul>{lista(grupos['sem'], 'sem')}</ul>
    </div>
    """)


def render_pagina_executiva(dados):
    """Renderiza a pagina Painel Executivo dentro do app Streamlit."""
    agora = _hora_brasilia()
    st.subheader("Painel Executivo — Pré-Abertura B3 (WIN/WDO)")
    st.caption(
        f"Horario de Brasilia: {agora.strftime('%d/%m/%Y %H:%M:%S')}  •  "
        f"Pano: {dados.get('data_hora_brasilia', '-') if dados else '-'}  •  "
        f"Modelo IA: {dados.get('modelo_ia_utilizado', '-') if dados else '-'}  •  Sem consumo de rede"
    )

    if not dados:
        st.warning("Nenhum pano de dados disponível. Execute o Morning Call primeiro.")
        return

    render_kpis(dados)
    st.divider()

    col_graf, col_breakdown = st.columns([2, 1])
    with col_graf:
        st.plotly_chart(fig_tendencia(dados), width="stretch")
    with col_breakdown:
        st.subheader("Breakdown de situacao")
        fig_donut, grupos = fig_donut_situacao(dados)
        st.plotly_chart(fig_donut, width="stretch")
        st.markdown(_bloco_breakdown(grupos), unsafe_allow_html=True)

    st.divider()
    st.subheader("Drivers WIN/WDO — variacao do dia")
    fig_barras, rows_barras = fig_barras_drivers(dados)
    st.plotly_chart(fig_barras, width="stretch")

    st.subheader("Tabela comparativa de drivers WIN/WDO")
    st.dataframe(
        tabela_drivers(dados),
        width="stretch",
        hide_index=True,
    )
    st.caption(
        "Sinal: Alta > +0.05%  |  Baixa < -0.05%  |  Lateral entre os dois. "
        "Valores apos o pano do Morning Call (sem rede)."
    )
