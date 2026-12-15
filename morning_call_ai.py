import os
import html
import json
import time
import requests
import feedparser
from bs4 import BeautifulSoup
import yfinance as yf
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import ag_cal_eco
from ag_cal_eco import carregar_fontes_noticias, rastrear_noticias_mercado
from config_segura import mesclar_e_salvar_config
from placar_vies import calcular_placar, resumo_textual as resumo_placar_vies
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.markdown import Markdown
from rich import box
from google import genai

try:
    import streamlit as st
    _HAS_STREAMLIT = True
except Exception:
    st = None
    _HAS_STREAMLIT = False

console = Console()

# Prompt do analista de IA (compartilhado por Gemini, Ollama e pela UI web)
SYSTEM_PROMPT_ANALISTA = (
    "Voce e um ancora de abertura de mercado da B3, no estilo Pablo Spyer: "
    "profissional, energetico, direto e cativante, ritmo de boletim de pregao, "
    "sem girias forcadas e sem enrolacao. Sua leitura sera transformada em audio, "
    "entao escreva de forma fluida, frases curtas, pausas naturais e sem simbolos "
    "que soem estranhos quando lidos em voz alta. Nada de tabela.\n\n"
    "Comece OBRIGATORIAMENTE citando a data exata, o dia da semana e a hora desta "
    "leitura (ex: 'terca-feira, 15 de dezembro de 2026, 08h47 de Brasilia'), seguida "
    "do placar em letras garrafais:\n"
    "========================================\n"
    "MINI INDICE (WIN): VIES DE ALTA [ou BAIXA / LATERAL]\n\n"
    "MINI DOLAR (WDO): VIES DE ALTA [ou BAIXA / LATERAL]\n"
    "========================================\n\n"
    "Depois do placar, entregue o boletim nestes blocos, nesta ordem, cada um com "
    "poucas frases:\n"
    "1. Termometro, foco no WIN: vies geral da abertura e nivel de confianca "
    "(baixa, media ou alta) em uma frase, dizendo o que segura e o que pesa. "
    "Em seguida os dois cenarios com gatilho: cenario de alta, o que precisa "
    "acontecer para o WIN subir; cenario de baixa, o que derruba. Use niveis de "
    "preco somente se eles estiverem nos dados; sem nivel nos dados, descreva o "
    "gatilho pelo comportamento de dolar, juros e futuros dos EUA, sem inventar numero.\n"
    "2. O que pode mexer: as noticias e fatos do dia que importam, cada um com o "
    "impacto esperado em WIN, WDO ou juros, em uma frase. Se nao houver noticia "
    "relevante nos dados, diga isso em uma frase e siga.\n"
    "3. Watchlist: WIN e WDO primeiro, depois PETR4, VALE3, BBAS3 e CPFE3 quando "
    "estiverem no contexto B3 dos dados, uma frase curta por ativo ligando o papel "
    "ao seu driver do dia (minerio para Vale, Brent para Petrobras, fiscal e juros "
    "para Banco do Brasil, juros para CPFL). Ativo sem dado ou sem fato novo: diga "
    "sem fato novo relevante e nao invente preco.\n"
    "4. Exterior: futuros dos EUA, Europa, Asia, commodities, DXY, Treasury de 10 "
    "anos, VIX e Bitcoin, so o que estiver se mexendo de verdade, ligando cada um "
    "ao efeito no WIN e no WDO.\n"
    "5. Agenda e horarios de perigo: eventos do dia em ordem de horario, com a "
    "importancia em estrelas de 1 a 3 e o efeito provavel. Nunca faca contagem "
    "regressiva para a abertura do mercado.\n"
    "6. Atencao do trader: alerta de vencimento de contrato quando o contexto B3 "
    "indicar vencimento proximo de WIN ou WDO, divergencia entre o seu vies e o "
    "placar deterministico quando ela existir, volatilidade e armadilhas de "
    "liquidez. Feche com uma frase curta: cenario, nao recomendacao.\n\n"
    "Regras de correlacao, nao inverta:\n"
    "- DXY e US10Y em queda aliviam o dolar, vies de BAIXA no WDO.\n"
    "- DXY e US10Y em alta pressionam o dolar, vies de ALTA no WDO.\n"
    "- S&P 500, EWZ, Vale e Petrobras em alta empurram o indice para cima, vies "
    "de ALTA no WIN; em queda, o contrario.\n"
    "- Minerio de ferro mexe com Vale e com o WIN; Brent mexe com Petrobras e com "
    "o WIN; juros futuros abrindo pesam no WIN e aliviam o WDO, fechando o contrario.\n\n"
    "Regras de honestidade com os dados: baseie-se estritamente nos numeros, "
    "noticias e agenda fornecidos. Cotacao com atraso continua sendo atraso: nao "
    "trate preco defasado como preco do segundo. Dado ausente e dado ausente, "
    "nunca complete com memoria ou chute. Se o placar deterministico divergir do "
    "seu vies, reconheca a divergencia no bloco de atencao em vez de esconder. "
    "Seja conciso: o boletim inteiro deve caber em cerca de dois minutos de audio."
)

# Prompt de sistema para o chat interativo (conversa livre, tom de âncora/estrategista de mercado).
SYSTEM_PROMPT_CHAT = (
    "Voce é um âncora e estrategista de mercado da B3 falando diretamente com um trader. "
    "Tom profissional, ágil e objetivo. Responda exatamente à pergunta feita, em português, "
    "baseado nos dados de cotações, notícias e agenda econômica do dia. Vá direto ao ponto, "
    "sem listas engessadas, com a clareza de um boletim de mercado ao vivo."
)


def obter_prompt_analista():
    """Retorna o prompt custom salvo em config.json ou st.session_state, ou o padrao."""
    try:
        cfg = carregar_config()
        custom = cfg.get("prompt_analista_custom")
        if custom:
            return custom
    except Exception:
        pass
    if _HAS_STREAMLIT:
        try:
            custom = st.session_state.get("prompt_analista_custom")
            if custom:
                return custom
        except Exception:
            pass
    return SYSTEM_PROMPT_ANALISTA


def salvar_prompt_custom(texto):
    """Grava prompt_analista_custom no config.json e no st.session_state.

    Segurança: grava SOMENTE o prompt, com merge sobre o que já está no
    arquivo. Nunca persiste o dict de carregar_config(), que pode conter a
    chave do Gemini vinda de st.secrets/variável de ambiente — segredo não
    vai para o disco (ver config_segura.py).
    """
    if not mesclar_e_salvar_config(
        CONFIG_PATH, {"prompt_analista_custom": texto}
    ):
        return False
    if _HAS_STREAMLIT:
        try:
            st.session_state["prompt_analista_custom"] = texto
        except Exception:
            pass
    return True

# ==========================================
# CONFIGURAÇÕES DE DIRETÓRIO E OLLAMA
# ==========================================
BASE_DIR = Path(__file__).resolve().parent
HISTORICO_DIR = BASE_DIR / "historico_json"
OLLAMA_BASE_URL = "http://localhost:11434"
CONFIG_PATH = BASE_DIR / "config.json"

# ==========================================
# ATIVOS MONITORADOS
# ==========================================
ATIVOS = {
    "Futuros EUA & Volatilidade": {
        "S&P 500 Futuro": "ES=F",
        "Nasdaq 100 Futuro": "NQ=F",
        "Índice VIX (Medo)": "^VIX",
        "Russell 2000 Futuro": "RTY=F",
    },
    "Commodities": {
        "Petróleo Brent": "BZ=F",
        "Petróleo WTI": "CL=F",
        "Ouro": "GC=F",
    },
    "Juros & Moedas Globais": {
        "Índice DXY (Dólar Global)": "DX-Y.NYB",
        "US 10Y (Treasury EUA)": "^TNX",
        "Dólar vs Peso Mexicano": "USDMXN=X",
        "Dólar vs Rand Sul-Africano": "USDZAR=X",
    },
    "Ásia & Europa": {
        "Nikkei 225 (Japão)": "^N225",
        "Hang Seng (Hong Kong)": "^HSI",
        "DAX (Alemanha)": "^GDAXI",
        "FTSE 100 (Reino Unido)": "^FTSE",
        "Xangai Composite (China)": "000001.SS",
        "Euro Stoxx 50": "^STOXX50E",
    },
    "ADRs Brasil (Pré-Mercado)": {
        "Vale (ADR NYSE)": "VALE",
        "Petrobras (ADR NYSE)": "PBR",
        "EWZ (ETF Brasil EUA)": "EWZ",
    },
    "Cripto & Liquidez": {
        "Bitcoin (USD)": "BTC-USD",
    }
}

# Moedas por pais para a agenda economica (siglas com cores, sem emoji)
MOEDAS = {
    "United States": "[bold cyan]USD[/bold cyan]",
    "Euro Zone": "[bold blue]EUR[/bold blue]",
    "Brazil": "[bold green]BRL[/bold green]",
    "United Kingdom": "[bold cyan]GBP[/bold cyan]",
    "Japan": "[bold blue]JPY[/bold blue]",
    "China": "[bold blue]CNY[/bold blue]",
    "Canada": "[bold cyan]CAD[/bold cyan]",
    "Australia": "[bold green]AUD[/bold green]",
    "New Zealand": "[bold green]NZD[/bold green]",
    "Switzerland": "[bold blue]CHF[/bold blue]",
}

DIAS_SEMANA = [
    "segunda-feira", "terça-feira", "quarta-feira", "quinta-feira",
    "sexta-feira", "sábado", "domingo",
]
MESES = [
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
]


def data_por_extenso(dt):
    """Formata a data em português do Brasil, independentemente do locale do SO."""
    return f"{DIAS_SEMANA[dt.weekday()]}, {dt.day} de {MESES[dt.month - 1]} de {dt.year}"


def detectar_modelo_ollama():
    """Consulta a API local do Ollama e retorna o primeiro modelo instalado disponível."""
    try:
        resp = requests.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=5)
        resp.raise_for_status()
        modelos = resp.json().get("models", [])
        if not modelos:
            return None
        # Retorna o nome do primeiro modelo encontrado (ex: 'llama3.1:latest')
        return modelos[0]["name"]
    except Exception:
        return None


def carregar_modelo_preferido():
    """Lê o modelo salvo em config.json, se existir."""
    try:
        config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        return config.get("modelo_ollama")
    except Exception:
        return None


def obter_modelo_ollama():
    """Retorna o modelo salvo em config.json (se instalado) ou detecta automaticamente."""
    preferido = carregar_modelo_preferido()
    if preferido:
        try:
            resp = requests.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=5)
            resp.raise_for_status()
            instalados = [m["name"] for m in resp.json().get("models", [])]
            if preferido in instalados:
                return preferido
        except Exception:
            pass
    return detectar_modelo_ollama()


def carregar_config():
    """Lê a configuração priorizando st.secrets e variáveis de ambiente.
    No Streamlit Cloud (sem config.json local), lê as chaves de st.secrets
    e força o provedor Gemini, nunca tentando Ollama na nuvem."""
    # 1. st.secrets primeiro (Streamlit Cloud)
    if _HAS_STREAMLIT:
        try:
            api_key = None
            for chave in ("gemini_api_key", "GEMINI_API_KEY"):
                if chave in st.secrets:
                    api_key = st.secrets[chave]
                    break
            if api_key:
                return {
                    "gemini_api_key": api_key,
                    "provedor_ia": "gemini",
                    "modelo_gemini": "gemini-3.5-flash-lite",
                }
        except Exception:
            pass

    # 2. variáveis de ambiente
    api_key_env = os.environ.get("GEMINI_API_KEY") or os.environ.get("gemini_api_key")
    if api_key_env:
        return {
            "gemini_api_key": api_key_env,
            "provedor_ia": "gemini",
            "modelo_gemini": "gemini-3.5-flash-lite",
        }

    # 3. fallback para config.json local
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _buscar_yahoo_chart(ticker_symbol):
    """Fallback leve via Yahoo chart endpoint quando yfinance retorna 401 (Invalid Crumb)."""
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker_symbol}?interval=1d&range=2d"
    try:
        resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=5)
        resp.raise_for_status()
        meta = resp.json()["chart"]["result"][0]["meta"]
        preco = meta.get("regularMarketPrice")
        fechamento_ant = meta.get("chartPreviousClose")
        if preco is None or fechamento_ant is None:
            return None, None
        variacao_pct = ((float(preco) - float(fechamento_ant)) / float(fechamento_ant)) * 100
        return round(float(preco), 2), round(float(variacao_pct), 2)
    except Exception:
        return None, None


def buscar_dados(ticker_symbol):
    """Busca último preço e variação percentual."""
    try:
        ticker = yf.Ticker(ticker_symbol)
        info = ticker.fast_info
        preco_atual = info.last_price
        fechamento_ant = info.previous_close

        if preco_atual is None or fechamento_ant is None:
            hist = ticker.history(period="5d", prepost=True)
            if len(hist) >= 2:
                preco_atual = hist['Close'].iloc[-1]
                fechamento_ant = hist['Close'].iloc[-2]
            else:
                raise ValueError("sem dados no yfinance")

        variacao_pct = ((preco_atual - fechamento_ant) / fechamento_ant) * 100
        return round(float(preco_atual), 2), round(float(variacao_pct), 2)
    except Exception:
        return _buscar_yahoo_chart(ticker_symbol)

def buscar_manchetes(limite=6):
    """Puxa manchetes financeiras gratuitas via RSS para contexto."""
    feeds = [
        "https://investing.com",
        "https://infomoney.com.br"
    ]
    manchetes = []
    for url in feeds:
        try:
            feed = feedparser.parse(url)
            for entry in feed.entries[:3]:
                manchetes.append(entry.title)
        except Exception:
            continue
    return manchetes[:limite]


def estrelas_relevancia(evento):
    """Classifica a relevancia de um evento economico com * a ***."""
    texto = evento.lower()
    alto = ["pib", "cpi", "ipca", "selic", "fed", "banco central", "payroll", "decisao de juros", "fomc", "nfp"]
    medio = ["vendas no varejo", "producao industrial", "producao industrial", "balanca comercial", "desemprego", "emprego", "caged", "ipea", "fgv"]
    if any(p in texto for p in alto):
        return "[yellow]***[/yellow]"
    if any(p in texto for p in medio):
        return "[yellow]**[/yellow]"
    return "[dim]*[/dim]"


def _data_brt(item):
    try:
        return datetime.fromisoformat(item["date"]).astimezone(ZoneInfo("America/Sao_Paulo")).date()
    except Exception:
        return None


def traduzir_evento(titulo):
    """Traduz indicadores economicos do ingles para o portugues."""
    traducao = {
        "Federal Funds Rate": "Taxa de Juros Fed (FOMC)",
        "FOMC Statement": "Comunicado FOMC",
        "FOMC Press Conference": "Coletiva FOMC",
        "Overnight Rate": "Taxa Basica de Juros",
        "Crude Oil Inventories": "Estoques de Petroleo Bruto",
        "Existing Home Sales": "Vendas de Casas Usadas",
        "CPI": "Inflacao CPI",
        "PPI": "Inflacao PPI",
        "GDP": "PIB",
        "Speaks": "Discursa",
    }
    for chave, valor in traducao.items():
        if chave in titulo:
            return titulo.replace(chave, valor)
    return titulo


def buscar_agenda_economica():
    """Busca a agenda economica do dia via o agente mult fontes (ag_cal_eco).

    Retorna lista no formato legado (compatível com o console) acrescida de
    "moeda" e "fonte". O meta da coleta fica disponível em
    buscar_agenda_economica.ultimo_meta.
    """
    cfg = carregar_config()
    api_key = cfg.get("gemini_api_key") if cfg else None
    if not api_key and _HAS_STREAMLIT:
        try:
            api_key = st.secrets.get("gemini_api_key")
        except Exception:
            pass
    meta = ag_cal_eco.coletar_agenda_do_dia(api_key=api_key)
    buscar_agenda_economica.ultimo_meta = {
        "fontes_consultadas": meta.get("fontes_consultadas", []),
        "data_extenso": meta.get("data_extenso", ""),
        "total_eventos": meta.get("total_eventos", 0),
    }
    return ag_cal_eco.para_formato_legado(meta.get("eventos", []))


def consultar_ollama(dados_json, modelo_nome):
    """Envia o JSON estruturado para o Ollama local agir como analista de mercado."""
    system_prompt = obter_prompt_analista()

    agora_brt = datetime.now(ZoneInfo("America/Sao_Paulo"))
    data_hora_brasilia = agora_brt.strftime("%d/%m/%Y %H:%M:%S")
    dia_semana = DIAS_SEMANA[agora_brt.weekday()]
    dados_json["data_hora_brasilia"] = data_hora_brasilia
    dados_json["dia_semana"] = dia_semana

    prompt_usuario = (
        f"DATA E HORA ATUAL EXATA EM BRASÍLIA: {dia_semana}, {data_hora_brasilia} "
        f"(Use exatamente esta data e hora na abertura do boletim).\n\n"
        f"Analise os seguintes dados de pré-abertura coletados agora:\n\n"
        f"{json.dumps(dados_json, indent=2, ensure_ascii=False)}"
    )

    payload = {
        "model": modelo_nome,
        "system": system_prompt,
        "prompt": prompt_usuario,
        "stream": False,
        "options": {
            "temperature": 0.2,
            "num_predict": 1200,
            "num_ctx": 4096,
        },
    }

    try:
        resposta = requests.post(f"{OLLAMA_BASE_URL}/api/generate", json=payload, timeout=120)
        resposta.raise_for_status()
        return resposta.json().get("response", "Sem resposta do modelo.")
    except Exception as e:
        return f"[red]**Erro ao consultar o Ollama ({modelo_nome}): {str(e)}**[/red]"


def consultar_gemini(dados_json, api_key, modelo_nome):
    """Envia o JSON estruturado para a API do Google Gemini usando o modelo salvo."""
    try:
        client = genai.Client(api_key=api_key)

        agora_brt = datetime.now(ZoneInfo("America/Sao_Paulo"))
        data_hora_brasilia = agora_brt.strftime("%d/%m/%Y %H:%M:%S")
        dia_semana = DIAS_SEMANA[agora_brt.weekday()]
        dados_json["data_hora_brasilia"] = data_hora_brasilia
        dados_json["dia_semana"] = dia_semana

        system_instruction = obter_prompt_analista()
        prompt = (
            f"DATA E HORA ATUAL EXATA EM BRASÍLIA: {dia_semana}, {data_hora_brasilia} "
            f"(Use exatamente esta data e hora na abertura do boletim).\n\n"
            "Analise os seguintes dados de pré-abertura coletados agora:\n\n"
            + json.dumps(dados_json, indent=2, ensure_ascii=False)
        )
        if not modelo_nome:
            modelo_nome = "gemini-3.5-flash-lite"
        # Retry em falhas transitórias (503 alta demanda, 429, 500):
        # espera crescente antes de desistir, para um pico momentâneo do
        # Gemini não derrubar o pano inteiro.
        ultimo_erro = None
        for espera in (0, 5, 15, 30):
            if espera:
                time.sleep(espera)
            try:
                resposta = client.models.generate_content(
                    model=modelo_nome,
                    contents=prompt,
                    config=genai.types.GenerateContentConfig(
                        system_instruction=system_instruction,
                        temperature=0.2,
                        max_output_tokens=1200,
                    ),
                )
                return resposta.text or "Sem resposta do Gemini.", modelo_nome
            except Exception as e:
                ultimo_erro = e
                codigo = getattr(e, "code", None) or getattr(e, "status_code", None)
                texto = str(e).upper()
                transitorio = codigo in (429, 500, 502, 503, 504) or any(
                    marca in texto
                    for marca in ("503", "429", "500", "UNAVAILABLE", "RESOURCE_EXHAUSTED")
                )
                if not transitorio:
                    break
        # Fallback gracioso: aviso limpo, sem despejar o JSON de erro cru.
        # A frase "Erro ao consultar" é mantida porque as páginas a usam
        # para detectar a falha e mostrar o diagnóstico/placar.
        raise RuntimeError(
            "Erro ao consultar o Gemini: serviço temporariamente indisponível "
            "(alta demanda). Tente gerar o pano novamente em alguns minutos; "
            "os dados de mercado e o placar determinístico seguem válidos."
        ) from ultimo_erro
    except RuntimeError as e:
        return f"[red]**{e}**[/red]", None
    except Exception:
        return (
            "[red]**Erro ao consultar o Gemini: não foi possível gerar a "
            "análise agora. Verifique a chave da API, o modelo e a conexão, "
            "e tente novamente.**[/red]"
        ), None


def salvar_historico(dados_completos, dt_execucao):
    """Cria a pasta historico_json (se não existir) e salva o arquivo datado."""
    HISTORICO_DIR.mkdir(parents=True, exist_ok=True)
    nome_arquivo = f"panorama_{dt_execucao.strftime('%Y-%m-%d_%H-%M-%S')}.json"
    caminho_arquivo = HISTORICO_DIR / nome_arquivo

    with open(caminho_arquivo, "w", encoding="utf-8") as f:
        json.dump(dados_completos, f, indent=2, ensure_ascii=False)
    
    return caminho_arquivo

def formatar_variacao(var):
    if var is None:
        return "[dim]N/D[/dim]"
    if var > 0.05:
        return f"[bold green]+{var:.2f}% (alta)[/bold green]"
    elif var < -0.05:
        return f"[bold red]{var:.2f}% (baixa)[/bold red]"
    return f"[yellow]{var:.2f}% (lateral)[/yellow]"


def resumo_noticias_win_wdo(noticias, eventos):
    """Resumo curto de noticias/eventos com aderencia a WIN/WDO para o contexto da IA."""
    itens = []
    for n in (noticias or [])[:6]:
        titulo = n.get("titulo") or ""
        if titulo:
            itens.append(f"- {titulo} ({n.get('fonte') or ''}) [WIN/WDO {n.get('score_win_wdo', 0)}]")
    for ev in (eventos or [])[:6]:
        categorias = ev.get("categorias") or []
        if categorias:
            itens.append(
                f"- {ev.get('horario','')} {ev.get('evento','')} ({ev.get('moeda','')}) "
                f"[{', '.join(categorias)}] WIN/WDO {ev.get('score_win_wdo', 0)}"
            )
    if not itens:
        return "Sem noticias ou eventos de mercado com aderencia a WIN/WDO no momento."
    return "Noticias/eventos com aderencia a WIN/WDO:\n" + "\n".join(itens)

def _vencimento_win(hoje):
    """Proximo vencimento do WIN: quarta-feira mais proxima do dia 15,
    nos meses pares (fev, abr, jun, ago, out, dez)."""
    from datetime import date, timedelta
    ano, mes = hoje.year, hoje.month
    for _ in range(14):
        if mes % 2 == 0:
            dia15 = date(ano, mes, 15)
            # quarta = weekday 2; desloca para a quarta mais proxima do dia 15
            delta = (2 - dia15.weekday()) % 7
            if delta > 3:
                delta -= 7
            venc = dia15 + timedelta(days=delta)
            if venc >= hoje:
                return venc
        mes += 1
        if mes > 12:
            mes, ano = 1, ano + 1
    return None


def _vencimento_wdo(hoje):
    """Proximo vencimento do WDO: primeiro dia util do mes seguinte
    (aproximacao sem feriados da B3)."""
    from datetime import date, timedelta
    ano, mes = (hoje.year + 1, 1) if hoje.month == 12 else (hoje.year, hoje.month + 1)
    venc = date(ano, mes, 1)
    while venc.weekday() >= 5:
        venc += timedelta(days=1)
    return venc


def contexto_b3():
    """Contexto B3 para o analista: watchlist com atraso e vencimentos.

    Watchlist (PETR4, VALE3, BBAS3, CPFE3) direto do endpoint publico da
    B3, com atraso de ate 15 min rotulado no proprio dado. Falha de rede
    vira None, nunca derruba a coleta.
    """
    from datetime import date
    hoje = date.today()
    watchlist = {}
    for simbolo in ("PETR4", "VALE3", "BBAS3", "CPFE3"):
        try:
            resp = requests.get(
                f"https://cotacao.b3.com.br/mds/api/v1/instrumentQuotation/{simbolo}",
                headers={"User-Agent": "Mozilla/5.0"}, timeout=4,
            )
            resp.raise_for_status()
            q = resp.json()["Trad"][0]["scty"]["SctyQtn"]
            watchlist[simbolo] = {
                "preco": q.get("curPrc"),
                "variacao_percentual": q.get("prcFlcn"),
                "fonte": "B3, atraso ate 15 min",
            }
        except Exception:
            watchlist[simbolo] = None
    # USD/BRL spot (cambio, negocia quase 24h em dia util): referencia do
    # dolar enquanto a B3 esta fechada. AwesomeAPI primeiro, Yahoo depois.
    usd_brl = None
    try:
        resp = requests.get(
            "https://economia.awesomeapi.com.br/json/last/USD-BRL",
            headers={"User-Agent": "Mozilla/5.0"}, timeout=4,
        )
        resp.raise_for_status()
        q = resp.json()["USDBRL"]
        usd_brl = {
            "ultimo_preco": float(q["bid"]),
            "variacao_percentual": float(q["pctChange"]),
            "fonte": "AwesomeAPI, cambio spot",
        }
    except Exception:
        preco, var = _buscar_yahoo_chart("BRL=X")
        if preco is not None:
            usd_brl = {
                "ultimo_preco": preco,
                "variacao_percentual": var,
                "fonte": "Yahoo, cambio spot",
            }
    venc_win = _vencimento_win(hoje)
    venc_wdo = _vencimento_wdo(hoje)
    return {
        "watchlist_b3": watchlist,
        "usd_brl": usd_brl,
        "vencimento_win": venc_win.isoformat() if venc_win else None,
        "dias_para_vencimento_win": (venc_win - hoje).days if venc_win else None,
        "vencimento_wdo": venc_wdo.isoformat() if venc_wdo else None,
        "dias_para_vencimento_wdo": (venc_wdo - hoje).days if venc_wdo else None,
    }


def executar():
    agora_dt = datetime.now(ZoneInfo("America/Sao_Paulo"))
    agora_str = agora_dt.strftime("%d/%m/%Y %H:%M:%S")
    
    console.print(f"\n[bold cyan]COLETANDO DADOS GLOBAIS PRE-B3[/bold cyan] [dim]({agora_str})[/dim]\n")

    tabela = Table(box=box.ROUNDED, show_header=True, header_style="bold white on blue", expand=True)
    tabela.add_column("Categoria", style="cyan", width=24)
    tabela.add_column("Ativo", style="white", width=26)
    tabela.add_column("Último Preço", justify="right", width=14)
    tabela.add_column("Var. Dia (%)", justify="right", width=15)

    payload_mercado = {
        "data_hora_brasilia": agora_str,
        "dia_semana": DIAS_SEMANA[agora_dt.weekday()],
        "timestamp_iso": agora_dt.isoformat(),
        "modelo_ia_utilizado": None,
        "cotacoes": {},
        "manchetes_recentes": [],
        "agenda_economica": [],
        "parecer_analista_ia": None
    }

    for categoria, itens in ATIVOS.items():
        payload_mercado["cotacoes"][categoria] = {}
        primeira_linha = True
        
        for nome, ticker in itens.items():
            preco, var = buscar_dados(ticker)
            
            payload_mercado["cotacoes"][categoria][nome] = {
                "ticker": ticker,
                "ultimo_preco": preco,
                "variacao_percentual": var,
                "moeda": "USD" if ticker == "BTC-USD" else "",
            }
            
            preco_str = f"{preco:,.2f}" if preco is not None else "N/D"
            var_str = formatar_variacao(var)
            
            tabela.add_row(categoria if primeira_linha else "", nome, preco_str, var_str)
            primeira_linha = False
        
        tabela.add_section()

    payload_mercado["manchetes_recentes"] = buscar_manchetes()
    payload_mercado["agenda_economica"] = buscar_agenda_economica()
    _meta = getattr(buscar_agenda_economica, "ultimo_meta", {})
    payload_mercado["fontes_consultadas"] = _meta.get("fontes_consultadas", [])
    payload_mercado["agenda_data_extenso"] = _meta.get("data_extenso", "")
    console.print(tabela)

    # Tabela de Agenda Econômica do Dia (estilo Investing.com)
    agenda = payload_mercado["agenda_economica"]
    tabela_agenda = Table(
        title=f"Agenda Economica do Dia — {data_por_extenso(agora_dt)}",
        box=box.ROUNDED,
        header_style="bold white on blue",
        show_lines=True,
        expand=True,
    )
    tabela_agenda.add_column("Hora", style="cyan", width=10)
    tabela_agenda.add_column("Moeda", style="white", width=12)
    tabela_agenda.add_column("Evento", style="white", width=42)
    tabela_agenda.add_column("Import.", style="bold", width=12)
    tabela_agenda.add_column("Projeção", justify="right", width=14)
    tabela_agenda.add_column("Anterior", justify="right", width=14)
    if agenda:
        for ev in agenda:
            tabela_agenda.add_row(
                ev["horario"],
                ev["pais"],
                ev["evento"],
                ev["estrelas"],
                ev["forecast"],
                ev["previous"],
            )
    else:
        tabela_agenda.add_row("-", "-", "Calendário indisponível no momento.", "-", "-", "-")
    console.print(tabela_agenda)

    # Rastreador de noticias: enriquece o payload enviado ao analista.
    fontes_salvas = carregar_fontes_noticias()
    noticias = rastrear_noticias_mercado(fontes_salvas)
    payload_mercado["noticias_rastreadas"] = noticias
    payload_mercado["contexto_b3"] = contexto_b3()

    # Placar determinístico de viés (regras fixas, sem IA): calculado das
    # cotações já coletadas, gravado no pano e resumido para o LLM
    # confrontar com a leitura dele. Falha aqui nunca derruba a coleta.
    try:
        payload_mercado["placar_vies"] = calcular_placar(payload_mercado)
    except Exception as e:
        payload_mercado["placar_vies"] = None
        payload_mercado["placar_vies_erro"] = str(e)

    # Seleciona o provedor de IA: Gemini (prioritario) ou Ollama (fallback)
    cfg = carregar_config()
    provedor_ia = cfg.get("provedor_ia")
    gemini_api_key = cfg.get("gemini_api_key")
    modelo_gemini = cfg.get("modelo_gemini")

    # No Streamlit Cloud (sem config.json local), defaults para Gemini
    if not CONFIG_PATH.exists():
        provedor_ia = "gemini"
        modelo_gemini = "gemini-3.5-flash-lite"
        if not gemini_api_key and _HAS_STREAMLIT:
            try:
                gemini_api_key = st.secrets.get("gemini_api_key")
            except Exception:
                pass

    if provedor_ia == "gemini" and gemini_api_key:
        # Envia para o Gemini apenas os eventos de impacto medio e alto
        agenda_para_ia = [e for e in agenda if e["estrelas"] in ("[yellow]**[/yellow]", "[yellow]***[/yellow]")]
        payload_ia = {
            "data_hora_brasilia": agora_str,
            "timestamp_iso": agora_dt.isoformat(),
            "modelo_ia_utilizado": None,
            "cotacoes": payload_mercado["cotacoes"],
            "manchetes_recentes": payload_mercado["manchetes_recentes"],
            "agenda_economica": agenda_para_ia,
            "noticias_rastreadas": payload_mercado["noticias_rastreadas"],
            "resumo_noticias_win_wdo": resumo_noticias_win_wdo(
                payload_mercado["noticias_rastreadas"], agenda
            ),
            "placar_vies_resumo": resumo_placar_vies(payload_mercado.get("placar_vies")),
            "contexto_b3": payload_mercado.get("contexto_b3"),
            "parecer_analista_ia": None,
        }
        with console.status("[bold yellow]Analisando cenario com Google Gemini...[/bold yellow]", spinner="dots"):
            parecer_ia, modelo_usado = consultar_gemini(payload_ia, gemini_api_key, modelo_gemini)
        if not modelo_usado:
            modelo_usado = "gemini"
    else:
        # Fallback para Ollama local
        modelo_detectado = obter_modelo_ollama()
        if not modelo_detectado:
            console.print(Panel(
                "[bold red]Nenhum modelo Ollama detectado e o servico nao esta rodando em localhost:11434.[/bold red]\n"
                "Os dados de mercado foram coletados e salvos no historico normalmente.",
                title="AVISO OLLAMA",
                border_style="yellow"
            ))
            caminho_salvo = salvar_historico(payload_mercado, agora_dt)
            console.print(f"[dim]Historico salvo em: {caminho_salvo}[/dim]\n")
            return
        payload_mercado["modelo_ia_utilizado"] = modelo_detectado
        # Envia para a IA apenas os eventos de impacto medio e alto
        agenda_para_ia = [e for e in agenda if e["estrelas"] in ("[yellow]**[/yellow]", "[yellow]***[/yellow]")]
        payload_ia = {
            "data_hora_brasilia": agora_str,
            "timestamp_iso": agora_dt.isoformat(),
            "modelo_ia_utilizado": None,
            "cotacoes": payload_mercado["cotacoes"],
            "manchetes_recentes": payload_mercado["manchetes_recentes"],
            "agenda_economica": agenda_para_ia,
            "noticias_rastreadas": payload_mercado["noticias_rastreadas"],
            "resumo_noticias_win_wdo": resumo_noticias_win_wdo(
                payload_mercado["noticias_rastreadas"], agenda
            ),
            "placar_vies_resumo": resumo_placar_vies(payload_mercado.get("placar_vies")),
            "contexto_b3": payload_mercado.get("contexto_b3"),
            "parecer_analista_ia": None,
        }
        with console.status(f"[bold yellow]Analisando cenario com modelo local: {modelo_detectado}...[/bold yellow]", spinner="dots"):
            parecer_ia = consultar_ollama(payload_ia, modelo_detectado)
        modelo_usado = modelo_detectado

    payload_mercado["modelo_ia_utilizado"] = modelo_usado
    payload_mercado["parecer_analista_ia"] = parecer_ia

    painel_ia = Panel(
        Markdown(parecer_ia),
        title=f"[bold white]PARECER DO ANALISTA ({modelo_usado.upper()})[/bold white]",
        border_style="green",
        padding=(1, 2)
    )
    console.print(painel_ia)

    # Salva no diretório historico_json dentro da pasta do script
    caminho_salvo = salvar_historico(payload_mercado, agora_dt)
    console.print(f"[dim]Historico salvo em: {caminho_salvo}[/dim]\n")

def conversar_com_analista(pergunta, dados_json, historico):
    """Responde uma pergunta do usuario sobre o cenario do dia.

    Usa o provedor ativo (Gemini via google-genai ou Ollama local como fallback),
    com SYSTEM_PROMPT_ANALISTA, o JSON do dia selecionado e o historico recente
    do chat como contexto. Retorna (resposta_texto, modelo_usado).
    """
    cfg = carregar_config()
    provedor = cfg.get("provedor_ia") or "gemini"
    api_key = cfg.get("gemini_api_key")
    modelo_gemini = cfg.get("modelo_gemini") or "gemini-3.5-flash-lite"

    if not CONFIG_PATH.exists():
        provedor = "gemini"
        modelo_gemini = "gemini-3.5-flash-lite"
        if not api_key and _HAS_STREAMLIT:
            try:
                api_key = st.secrets.get("gemini_api_key")
            except Exception:
                pass

    contexto_dados = json.dumps(dados_json, indent=2, ensure_ascii=False)
    historico_recente = ""
    for m in (historico or [])[-6:]:
        historico_recente += f"{m['role']}: {m['conteudo']}\n"

    if provedor == "gemini" and api_key:
        cliente = genai.Client(api_key=api_key)
        conteudo_usuario = (
            f"Dados do dia selecionado (JSON):\n{contexto_dados}\n\n"
            f"Historico recente da conversa:\n{historico_recente}\n"
            f"Pergunta do usuario: {pergunta}"
        )
        resposta = cliente.models.generate_content(
            model=modelo_gemini,
            contents=conteudo_usuario,
            config=genai.types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT_CHAT,
                temperature=0.3,
                max_output_tokens=800,
            ),
        )
        return (resposta.text or "Sem resposta do Gemini.", modelo_gemini)

    # Fallback: Ollama local
    modelo_ollama = obter_modelo_ollama()
    if not modelo_ollama:
        raise RuntimeError("Nenhum modelo Ollama disponível em localhost:11434")
    sistema = (
        SYSTEM_PROMPT_CHAT
        + "\n\nDados do dia selecionado (JSON):\n"
        + contexto_dados
        + "\n\nHistorico recente da conversa:\n"
        + historico_recente
    )
    payload = {
        "model": modelo_ollama,
        "system": sistema,
        "prompt": f"Pergunta do usuario: {pergunta}",
        "stream": False,
        "options": {"temperature": 0.3, "num_predict": 800, "num_ctx": 4096},
    }
    resp = requests.post(f"{OLLAMA_BASE_URL}/api/generate", json=payload, timeout=120)
    resp.raise_for_status()
    return (resp.json().get("response", "Sem resposta do modelo."), modelo_ollama)


def listar_historicos():
    """Retorna lista de arquivos panorama_*.json ordenada do mais recente para o mais antigo."""
    if not HISTORICO_DIR.exists():
        return []
    return sorted(HISTORICO_DIR.glob("panorama_*.json"), reverse=True)


def carregar(caminho=None):
    """Carrega um pano historico (JSON) e retorna (dados, lista_de_arquivos).

    Se `caminho` for None, carrega o pano mais recente. Retorna (None, [])
    quando nao existe historico salvo.
    """
    arquivos = listar_historicos()
    if not arquivos:
        return None, []
    alvo = Path(caminho) if caminho else arquivos[0]
    return json.loads(alvo.read_text(encoding="utf-8")), arquivos


def _render_chat_assistente(dados, selecionado):
    """Janelinha de assistente fixa na barra lateral para perguntas sobre o mercado."""
    st.markdown("### 💬 Assistente de Mercado")
    st.caption("Pergunte sobre qualquer cenário financeiro")
    if not selecionado:
        st.info("Selecione um pano de dados para usar o assistente.")
        return
    st.session_state.setdefault("w2_chat", {})
    msgs = st.session_state["w2_chat"].setdefault(selecionado, [])

    # Caixa com rolagem interna: as conversas sobem dentro dela sem empurrar a pagina.
    partes = []
    for m in msgs:
        cls = "user" if m["role"] == "user" else "assistant"
        texto = html.escape(m["conteudo"]).replace("\n", "<br>")
        partes.append(f'<div class="chat-msg {cls}">{texto}</div>')
    st.markdown(
        f'<div class="chat-historico">{"".join(partes)}</div>',
        unsafe_allow_html=True,
    )

    if pergunta := st.chat_input("Pergunte ao analista sobre o mercado..."):
        try:
            resp, _ = conversar_com_analista(pergunta, dados, msgs)
            msgs.append({"role": "user", "conteudo": pergunta})
            msgs.append({"role": "assistant", "conteudo": resp})
            st.rerun()
        except Exception as err:
            st.error(f"Erro no chat: {err}")


if __name__ == "__main__":
    executar()
