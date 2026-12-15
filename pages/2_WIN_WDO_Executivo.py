import asyncio
import hmac
import html
import json
import logging
import math
import os
import re
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import edge_tts
import plotly.graph_objects as go
import requests
import streamlit as st

from auth_gate import exigir_senha

# Gate também aqui: a URL direta desta página não pode contornar a senha.
exigir_senha(mostrar_sair=False)

from morning_call_ai import (
    CONFIG_PATH,
    DIAS_SEMANA,
    HISTORICO_DIR,
    carregar,
    carregar_config,
    consultar_gemini,
    consultar_ollama,
    conversar_com_analista,
    data_por_extenso,
    executar as executar_morning_call,
    obter_modelo_ollama,
    obter_prompt_analista,
    salvar_prompt_custom,
)

# Import tolerante: _render_chat_assistente entrou no morning_call_ai no
# mesmo commit que passou a importa-lo aqui. Se o Streamlit Cloud estiver
# com o modulo antigo em cache (sem reboot), o import direto derruba a
# pagina inteira com ImportError; assim, so o chat fica indisponivel.
try:
    from morning_call_ai import _render_chat_assistente
except ImportError:
    def _render_chat_assistente(dados, selecionado):
        st.caption("Assistente indisponível: reinicie o app (reboot) para atualizar os módulos.")

try:
    from ag_cal_eco import (
        _normalizar,
        _url_seguro,
        carregar_fontes_noticias,
        salvar_fontes_noticias,
    )
except ImportError as exc:
    st.error("Erro ao importar ag_cal_eco.")
    st.exception(exc)
    st.stop()

# Funcoes de renderizacao e dados da pagina executiva. Elas viviam so no
# app_web2.py, que nao pode ser importado (executa a UI inteira ao importar);
# por isso foram extraidas para executivo_helpers.py, na raiz do projeto.
from executivo_helpers import (
    _box_topo,
    _fig_box1_win_wdo,
    _fig_box2_b3_barras,
    _gerar_audio,
    _render_barra_criptos,
    _render_box3_sentimento,
    _render_box4_mundo_em_alta,
    _render_box5_vetores_macro,
    _render_box6_alertas,
    _render_kpi,
    achar,
    aplicar_css_executivo,
    limpar_estrelas,
    status_pregao,
)

# Import tolerante: se o Streamlit Cloud estiver com o executivo_helpers
# antigo em cache, so os valores ao vivo somem; a pagina nao cai.
try:
    from executivo_helpers import buscar_win_wdo_b3, render_rodape_atrasos
except ImportError:
    def buscar_win_wdo_b3():
        return {}

    def render_rodape_atrasos():
        pass

# Placar determinístico de viés (módulo puro, sem IA). Import tolerante
# pelo mesmo motivo do chat: cache antigo no Streamlit Cloud não pode
# derrubar a página.
try:
    from placar_vies import comparar_com_parecer, obter_ou_calcular
except ImportError:
    comparar_com_parecer = None
    obter_ou_calcular = None

BR_TZ = ZoneInfo("America/Sao_Paulo")
COR_LARANJA = "#F97316"
COR_AZUL = "#38BDF8"
COR_VERDE = "#10B981"
COR_VERMELHO = "#EF4444"
COR_AMARELO = "#F59E0B"
COR_ROXO = "#A855F7"
COR_CINZA = "#94A3B8"

VOZES_TTS_PT_BR = [
    "pt-BR-AntonioNeural",
    "pt-BR-FranciscaNeural",
    "pt-BR-ThalitaMultilingualNeural",
]

PRESETS_TTS = {
    "Padrão Âncora": {"rate": "+0%", "pitch": "+0Hz"},
    "Narrador Rápido": {"rate": "+15%", "pitch": "+0Hz"},
    "Grave/Cadenciado": {"rate": "-10%", "pitch": "-5Hz"},
    "Animado/Agudo": {"rate": "+5%", "pitch": "+8Hz"},
}

ATIVOS_B3_WIN = [
    ("EWZ (ETF Brasil EUA)", "EWZ"),
    ("Vale (ADR NYSE)", "VALE"),
    ("Petrobras (ADR NYSE)", "PBR"),
    ("S&P 500 Futuro", "S&P 500"),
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


def _valor_vies(linha):
    """Extrai so o vies da linha ('VIES DE ALTA'), mesmo se a IA emendar o
    texto seguinte na mesma linha (ex.: 'VIES DE ALTA Bom dia, investidor!')."""
    if not linha:
        return "N/D"
    m = re.search(r"vies(?:\s+de)?\s+(alta|baixa|lateral)", _normalizar(linha))
    if m:
        return f"VIES DE {m.group(1).upper()}"
    return linha.split(":", 1)[-1].strip() or "N/D"


def _cor_score(score, ativo):
    if score is None or -15 < score < 15:
        return COR_CINZA
    if ativo == "WIN":
        return COR_VERDE if score > 0 else COR_VERMELHO
    # WDO: dólar em alta = pressão (laranja); em baixa = alívio (azul).
    return COR_LARANJA if score > 0 else COR_AZUL


def _render_placar_vies(dados):
    """Seção do placar determinístico: score, cobertura, porquê e IA x regras."""
    if obter_ou_calcular is None:
        st.caption("Placar determinístico indisponível: reinicie o app (reboot) para atualizar os módulos.")
        return
    try:
        placar = obter_ou_calcular(dados)
    except Exception:
        logging.exception("Falha ao calcular placar de viés")
        st.caption("Placar determinístico indisponível neste pano.")
        return

    _box_topo(
        "PLACAR DETERMINÍSTICO DE VIÉS (REGRAS, SEM IA)",
        f"Pesos v{placar.get('versao_pesos', 1)} • cobertura {round(100 * (placar.get('cobertura') or 0))}% "
        f"({placar.get('ativos_presentes', 0)}/{placar.get('ativos_total', 0)} fatores) • "
        "score de -100 (baixa forte) a +100 (alta forte)",
    )
    c_win, c_wdo, c_porque = st.columns([1, 1, 2], gap="small")
    for col, ativo, chave_score, chave_rotulo in (
        (c_win, "WIN", "score_win", "rotulo_win"),
        (c_wdo, "WDO", "score_wdo", "rotulo_wdo"),
    ):
        score = placar.get(chave_score)
        cor = _cor_score(score, ativo)
        with col:
            st.markdown(
                _html(f"""
                <div style="background:#0F172A;border:1px solid {cor};border-radius:10px;padding:12px;text-align:center;">
                    <div style="font-size:11px;font-weight:700;color:#94A3B8;">{ativo}</div>
                    <div style="font-size:38px;font-weight:900;color:{cor};line-height:1.1;">{score:+.0f}</div>
                    <div style="font-size:12px;font-weight:700;color:#F8FAFC;">{html.escape(str(placar.get(chave_rotulo, '-')))}</div>
                </div>
                """),
                unsafe_allow_html=True,
            )
    with c_porque:
        contribs = placar.get("contribuicoes") or []
        a_favor = [c for c in contribs if c["contribuicao_win"] > 0][:4]
        contra = [c for c in contribs if c["contribuicao_win"] < 0][:4]
        linhas = []
        if a_favor:
            linhas.append(
                "**Empurrando o WIN p/ cima:** "
                + ", ".join(
                    f"{c['ativo']} ({c['contribuicao_win']:+.1f} pts, var. {c['variacao_percentual']:+.2f}%)"
                    for c in a_favor
                )
            )
        if contra:
            linhas.append(
                "**Puxando o WIN p/ baixo:** "
                + ", ".join(
                    f"{c['ativo']} ({c['contribuicao_win']:+.1f} pts, var. {c['variacao_percentual']:+.2f}%)"
                    for c in contra
                )
            )
        st.markdown("\n\n".join(linhas) if linhas else "_Sem contribuições neste pano._")

    # Confronto com o viés declarado no parecer da IA.
    if comparar_com_parecer is not None:
        comp = comparar_com_parecer(placar, dados.get("parecer_analista_ia") or "")
        for ativo in ("win", "wdo"):
            info = comp.get(ativo) or {}
            rotulo = "WIN" if ativo == "win" else "WDO"
            if info.get("status") == "divergencia":
                st.warning(
                    f"⚠️ Divergência no {rotulo}: o placar aponta {info.get('sinal_placar')} "
                    f"({info.get('score'):+.0f}) e a IA declarou {info.get('sinal_ia')}. "
                    "Confira notícia/agenda ou dado defasado antes de operar."
                )
            elif info.get("status") == "convergencia":
                st.success(
                    f"✅ Convergência no {rotulo}: placar e IA apontam {info.get('sinal_placar')}."
                )


aplicar_css_executivo()

dados, arquivos = carregar()

if dados is None:
    with st.spinner("Coletando dados iniciais..."):
        try:
            executar_morning_call()
        except Exception as e:
            st.error(f"Falha na coleta inicial: {e}")
            st.stop()
    st.rerun()

with st.sidebar:
    st.markdown("### ⚡ MORNING CALL B3")
    st.caption("WIN & WDO • Executive Dark")
    st.divider()
    if st.button("Executar Inteligência", width="stretch"):
        with st.spinner("Executando a Inteligência..."):
            try:
                executar_morning_call()
                st.session_state["gemini_alerta"] = True
            except Exception as e:
                st.error(f"Falha ao executar: {e}")
        st.rerun()
    st.divider()
    _alerta = "🔴 " if st.session_state.get("gemini_alerta") else ""
    pagina = st.radio(
        "DASHBOARD MENU",
        ["Visão Geral", "Drivers WIN & Ranking", "Rastreador Econômico",
         f"{_alerta}Análise do Gemini", "Histórico"],
        index=0,
    )
    st.divider()
    selecionado = None
    if arquivos:
        nomes = [a.name for a in arquivos]
        selecionado = st.selectbox("Pano de dados", nomes, index=0)
        dados, _ = carregar(Path(HISTORICO_DIR, selecionado))
    st.divider()
    _render_chat_assistente(dados, selecionado)

if dados is None:
    st.warning("Nenhum pano encontrado em historico_json/.")
    st.stop()

st.markdown(
    _html(f"""
    <div class="topo-exec">
        <div>
            <div style="font-size:16px;font-weight:800;color:#F8FAFC;">B3 MORNING CALL — SALA DE PRÉ-ABERTURA (WIN & WDO)</div>
            <div style="font-size:11px;color:#94A3B8;">Pano: {html.escape(dados.get("data_hora_brasilia", ""))} • IA: {html.escape(dados.get("modelo_ia_utilizado", "-"))} • BRT: {datetime.now(BR_TZ).strftime("%H:%M:%S")}</div>
        </div>
        <div style="font-size:12px;font-weight:700;color:#F97316;">{html.escape(status_pregao())}</div>
    </div>
    """),
    unsafe_allow_html=True,
)

if pagina == "Visão Geral":
    _ctx_b3 = dados.get("contexto_b3") or {}
    _usd_brl = _ctx_b3.get("usd_brl")
    kpis = [
        ("EWZ (Brasil na NYSE)", achar(dados, "EWZ (ETF Brasil EUA)")),
        ("USD/BRL (câmbio)", _usd_brl or achar(dados, "Dólar vs Peso Mexicano")),
        ("S&P 500 Futuro", achar(dados, "S&P 500 Futuro")),
        ("US 10Y (Treasury EUA)", achar(dados, "US 10Y (Treasury EUA)")),
        ("Índice DXY (Dólar Global)", achar(dados, "Índice DXY (Dólar Global)")),
        ("Petróleo Brent", achar(dados, "Petróleo Brent")),
    ]
    _detalhes_kpi = {
        "EWZ (Brasil na NYSE)": "preço em US$",
        "USD/BRL (câmbio)": "spot, quase 24h" if _usd_brl else "USD/MXN (pano antigo)",
    }
    cols_k = st.columns(6, gap="small")
    for (rot, obj), col in zip(kpis, cols_k):
        with col:
            _render_kpi(
                rot,
                _fmt_num((obj or {}).get("ultimo_preco"), ",.2f"),
                (obj or {}).get("variacao_percentual"),
                detalhe=_detalhes_kpi.get(rot, ""),
            )

    _render_placar_vies(dados)

    r1_1, r1_2, r1_3 = st.columns(3, gap="small")
    with r1_1:
        _box_topo("COMPARATIVO WIN / WDO (%)", "Vetor risco/índice vs pressão dólar/juros")
        st.plotly_chart(_fig_box1_win_wdo(dados), config={"displayModeBar": False}, width="stretch")
    with r1_2:
        _box_topo("ATIVOS B3 / WIN (%)", "Principais referências ligadas ao índice")
        st.plotly_chart(_fig_box2_b3_barras(dados), config={"displayModeBar": False}, width="stretch")
    with r1_3:
        _box_topo("VETORES & SENTIMENTO", "Destaques do pano + sentimento do mercado")
        _render_box3_sentimento(dados)

    r2_1, r2_2, r2_3 = st.columns(3, gap="small")
    with r2_1:
        _box_topo("MUNDO EM ALTA", "Ativos globais com variação positiva")
        _render_box4_mundo_em_alta(dados)
    with r2_2:
        _box_topo("TERMÔMETRO MACRO", "S&P 500, US 10Y, DXY, Brent e EWZ")
        _render_box5_vetores_macro(dados)
    with r2_3:
        _box_topo("ALERTAS DE NOTÍCIAS", "Sinais macro, fiscais e de fluxo em destaque")
        _render_box6_alertas(dados, limite=4)

elif pagina == "Drivers WIN & Ranking":
    st.subheader("Drivers do WIN & Ranking Completo")
    st.plotly_chart(_fig_box2_b3_barras(dados), config={"displayModeBar": False}, width="stretch")
    rows = []
    for cat, mapa in (dados.get("cotacoes") or {}).items():
        for nome, v in mapa.items():
            var = v.get("variacao_percentual")
            rows.append({
                "Ativo": nome,
                "Ticker": v.get("ticker", "-"),
                "Categoria": cat,
                "Último": _fmt_num(v.get("ultimo_preco"), ",.2f"),
                "Variação": _fmt_num(var, "+.2f", "", "%") if var is not None else "N/D",
                "_v": float(var) if var is not None else -9999.0,
            })
    rows.sort(key=lambda r: r["_v"], reverse=True)
    st.dataframe([{k: v for k, v in r.items() if k != "_v"} for r in rows], width="stretch", hide_index=True)

elif pagina == "Rastreador Econômico":
    st.subheader(f"Rastreador Econômico — {data_por_extenso(datetime.now(BR_TZ))}")
    st.caption(
        "Calendário do dia filtrado pelo que tem relação com a B3: Brasil, EUA, "
        "China, zona do euro, Reino Unido e Japão, com importância de 2 a 3 "
        "estrelas ou relevância alta para WIN/WDO. Evento de outro país só "
        "aparece se puder mexer com dólar, juros, commodities ou fluxo pra cá."
    )
    agenda = dados.get("agenda_economica") or []
    mostrar_todos = st.toggle("Mostrar todos os eventos do pano", value=False, key="w2_agenda_todos")
    _moedas_b3 = {"BRL", "USD", "CNY", "EUR", "GBP", "JPY"}
    _paises = {
        "BRL": "Brasil", "USD": "EUA", "CNY": "China",
        "EUR": "Zona do euro", "GBP": "Reino Unido", "JPY": "Japão",
    }

    def _relevante_b3(e):
        estrelas = limpar_estrelas(e.get("estrelas", ""))
        return (e.get("moeda") in _moedas_b3 and len(estrelas) >= 2) or int(e.get("score_win_wdo") or 0) >= 3

    agenda_exibida = agenda if mostrar_todos else [e for e in agenda if _relevante_b3(e)]
    agenda_exibida = sorted(agenda_exibida, key=lambda e: e.get("horario", ""))
    if agenda_exibida:
        st.dataframe(
            [
                {
                    "Hora": e.get("horario", ""),
                    "País": _paises.get(e.get("moeda", ""), e.get("moeda", "")),
                    "Evento": e.get("evento", ""),
                    "Importância": limpar_estrelas(e.get("estrelas", "")),
                    "Atual": e.get("actual", "-"),
                    "Projeção": e.get("forecast", ""),
                    "Anterior": e.get("previous", ""),
                    "Relevância WIN/WDO": int(e.get("score_win_wdo") or 0),
                }
                for e in agenda_exibida
            ],
            width="stretch", hide_index=True,
        )
        st.caption(
            f"{len(agenda_exibida)} de {len(agenda)} eventos do pano. "
            "Fontes da coleta: Forex Factory, TradingView e RSS brasileiro."
        )
    elif agenda:
        st.info("Nenhum evento relevante para a B3 neste pano. Ligue o filtro acima para ver todos.")
    else:
        st.info("Sem agenda neste pano. Gere um pano novo para coletar o calendário do dia.")

    # Linha do agora: o widget nao marca a hora atual, entao marcamos aqui
    # e apontamos o proximo evento relevante do pano.
    @st.fragment(run_every="60s")
    def _linha_do_agora():
        agora = datetime.now(BR_TZ)
        proximos = [e for e in agenda_exibida if e.get("horario", "") >= agora.strftime("%H:%M")]
        if proximos:
            prox = proximos[0]
            texto_prox = f"próximo evento relevante: {prox.get('horario', '')} — {prox.get('evento', '')}"
        else:
            texto_prox = "sem evento relevante restante hoje neste pano"
        st.markdown(
            f"<div style='border-top:2px solid #38BDF8;margin:10px 0 4px 0;'>"
            f"<span style='background:#38BDF8;color:#082F49;font-weight:800;"
            f"padding:1px 8px;border-radius:4px;font-size:12px;'>"
            f"AGORA {agora.strftime('%H:%M')} BRT</span> "
            f"<span style='color:#94A3B8;font-size:13px;'>{texto_prox}</span></div>",
            unsafe_allow_html=True,
        )

    _linha_do_agora()

    # Widget oficial e gratuito do Investing.com (sem API publica; o widget
    # e o caminho oferecido por eles, com credito). Paises: Brasil, EUA,
    # China, zona do euro, Reino Unido e Japao.
    st.markdown("**Calendário Investing.com (ao vivo)**")
    st.components.v1.iframe(
        "https://sslecal2.investing.com/?columns=exc_flags,exc_currency,"
        "exc_importance,exc_actual,exc_forecast,exc_previous"
        "&features=datepicker,timezone&countries=32,5,37,72,4,35"
        "&calType=day&timeZone=12&lang=12",
        height=520,
        scrolling=True,
    )
    st.caption("Calendário Econômico fornecido por Investing.com Brasil.")
    col_u, col_b = st.columns([4, 1])
    with col_u:
        nova_url = st.text_input("Adicionar URL/RSS", key="w2_url")
    with col_b:
        if st.button("Adicionar", width="stretch"):
            if nova_url and _url_seguro(nova_url):
                fs = carregar_fontes_noticias()
                if nova_url not in fs:
                    fs.append(nova_url)
                    salvar_fontes_noticias(fs)
                    st.success("Fonte salva.")
            else:
                st.error("URL bloqueada ou inválida.")
    _render_box6_alertas(dados, limite=10)

elif pagina in ("Análise do Gemini", "🔴 Análise do Gemini"):
    st.session_state["gemini_alerta"] = False
    st.subheader("Análise da Inteligência, Vozes & Chat")
    parecer = dados.get("parecer_analista_ia") or ""
    # _normalizar devolve minusculo e sem acentos: a busca tem que ser assim
    # tambem, senao nunca casa e os cards caem no "N/D".
    win = next((l for l in parecer.splitlines() if "mini indice" in _normalizar(l)), None)
    wdo = next((l for l in parecer.splitlines() if "mini dolar" in _normalizar(l)), None)
    # Valores ao vivo direto da B3 (contrato vigente, maior volume).
    ao_vivo = {}
    try:
        ao_vivo = buscar_win_wdo_b3() or {}
    except Exception:
        logging.exception("Falha ao buscar WIN/WDO na B3")

    def _detalhe(cotacao, casas):
        if not cotacao:
            return ""
        preco = f"{cotacao['ultimo_preco']:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")
        return f"{cotacao['simbolo']} {preco} pts (B3, atraso até 15 min)"

    cot_win, cot_wdo = ao_vivo.get("win"), ao_vivo.get("wdo")

    # Sem parecer da IA (ex.: Gemini indisponível), o viés dos cards vem do
    # placar determinístico em vez de cair no "N/D" mesmo com preço da B3.
    vies_win, vies_wdo = _valor_vies(win), _valor_vies(wdo)
    if "N/D" in (vies_win, vies_wdo) and obter_ou_calcular is not None:
        try:
            placar_fb = obter_ou_calcular(dados) or {}
        except Exception:
            logging.exception("Falha ao calcular placar para fallback dos cards")
            placar_fb = {}
        if vies_win == "N/D" and placar_fb.get("rotulo_win"):
            vies_win = f"{placar_fb['rotulo_win']} (placar)"
        if vies_wdo == "N/D" and placar_fb.get("rotulo_wdo"):
            vies_wdo = f"{placar_fb['rotulo_wdo']} (placar)"
    if vies_win == "N/D":
        vies_win = "Sem viés (IA indisponível)"
    if vies_wdo == "N/D":
        vies_wdo = "Sem viés (IA indisponível)"

    c1, c2 = st.columns(2)
    with c1:
        _render_kpi(
            "MINI ÍNDICE (WIN)", vies_win,
            (cot_win or {}).get("variacao_percentual"), _detalhe(cot_win, 0),
        )
    with c2:
        _render_kpi(
            "MINI DÓLAR (WDO)", vies_wdo,
            (cot_wdo or {}).get("variacao_percentual"), _detalhe(cot_wdo, 1),
        )

    corpo = parecer
    # Remove so o prefixo do vies de cada linha, preservando o texto que a
    # IA possa ter emendado na mesma linha (ex.: o "Bom dia, investidor!").
    corpo = re.sub(
        r"(?im)^[^\n]*mini\s+[ií]ndice[^\n:]*:\s*vi[eé]s(?:\s+de)?\s+(?:alta|baixa|lateral)\s*",
        "", corpo, count=1,
    )
    corpo = re.sub(
        r"(?im)^[^\n]*mini\s+d[oó]lar[^\n:]*:\s*vi[eé]s(?:\s+de)?\s+(?:alta|baixa|lateral)\s*",
        "", corpo, count=1,
    )
    corpo = re.sub(r"^={5,}\s*", "", corpo, flags=re.M).strip()
    if "Erro ao consultar" in corpo:
        # IA fora do ar: aviso limpo + placar determinístico sozinho,
        # sem despejar o erro cru na tela.
        st.warning(
            "Análise da IA indisponível neste pano (Gemini fora do ar ou "
            "sobrecarregado). Os preços e o placar determinístico abaixo "
            "seguem válidos — tente gerar o pano novamente em alguns minutos."
        )
        _render_placar_vies(dados)
    else:
        st.markdown(corpo or "_Sem parecer disponível._")

    cv, cp, cb = st.columns([1, 1, 1])
    with cv:
        voz_sel = st.selectbox("Voz", VOZES_TTS_PT_BR, key="w2_voz")
    with cp:
        preset_sel = st.selectbox("Tom", list(PRESETS_TTS.keys()), key="w2_preset")
    with cb:
        if st.button("🔊 Ouvir Análise em Áudio", width="stretch") and corpo:
            tom = PRESETS_TTS[preset_sel]
            try:
                mp3 = _gerar_audio(corpo, voz_sel, tom["rate"], tom["pitch"])
                if mp3:
                    st.audio(mp3, format="audio/mp3", autoplay=True)
            except Exception:
                logging.exception("Falha TTS")
                st.error("Erro ao gerar áudio.")

    with st.expander("⚙️ Editar Prompt do Analista"):
        p_novo = st.text_area("Prompt", value=obter_prompt_analista(), height=180, key="w2_prompt")
        if st.button("Salvar e Rodar IA", width="stretch") and salvar_prompt_custom(p_novo):
            with st.spinner("Consultando IA..."):
                try:
                    cfg = carregar_config()
                    agora_brt = datetime.now(BR_TZ)
                    dados["data_hora_brasilia"] = agora_brt.strftime("%d/%m/%Y %H:%M:%S")
                    dados["dia_semana"] = DIAS_SEMANA[agora_brt.weekday()]
                    prov = cfg.get("provedor_ia") or "gemini"
                    chave_g = cfg.get("gemini_api_key")
                    mod_g = cfg.get("modelo_gemini") or "gemini-3.5-flash"
                    if not CONFIG_PATH.exists():
                        prov, mod_g = "gemini", "gemini-3.5-flash-lite"
                        if not chave_g:
                            try:
                                chave_g = st.secrets.get("gemini_api_key")
                            except Exception:
                                pass
                    if prov == "gemini" and chave_g:
                        novo_p, _ = consultar_gemini(dados, chave_g, mod_g)
                    else:
                        mod_o = obter_modelo_ollama()
                        if not mod_o:
                            raise RuntimeError("Ollama indisponível.")
                        novo_p = consultar_ollama(dados, mod_o)
                    if selecionado:
                        p_arq = Path(HISTORICO_DIR, selecionado)
                        obj = json.loads(p_arq.read_text(encoding="utf-8"))
                        obj["parecer_analista_ia"] = novo_p
                        p_arq.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")
                    st.rerun()
                except Exception as e:
                    st.error(f"Erro ao rodar IA: {e}")

elif pagina == "Histórico":
    st.subheader("Panos Salvos")
    if arquivos:
        st.dataframe(
            [{"Arquivo": a.name, "Data/Hora": a.stem.replace("panorama_", "").replace("_", " ")} for a in arquivos],
            width="stretch", hide_index=True,
        )
    else:
        st.info("Nenhum pano salvo.")

_render_barra_criptos()
render_rodape_atrasos()
