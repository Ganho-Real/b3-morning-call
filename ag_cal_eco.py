"""ag_cal_eco.py - Agente de Calendario Economico.

Varre multiplas fontes publicas (Forex Factory JSON, TradingView Calendar e
feeds RSS financeiros brasileiros), deduplica, traduz e cataloga a agenda
economica do dia para o Morning Call B3.

- Cada fonte tem timeout de 8 segundos: uma fonte lenta/nunca atrase o sistema.
- Chaves de API nunca sao gravadas no codigo: a chave do Gemini e lida de
  config.json so em tempo de execucao, apenas para traduzir termos novos.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from urllib.parse import urlparse
import socket
import ipaddress
import unicodedata

import feedparser
import requests

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
DICIONARIO_PATH = BASE_DIR / "dicionario_traducoes.json"
BR_TZ = ZoneInfo("America/Sao_Paulo")
TIMEOUT = 8

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
}

# Moedas alvo e seus nomes em portugues (sigla -> pais)
MOEDAS = {
    "USD": "Estados Unidos",
    "EUR": "Euro Zone",
    "BRL": "Brasil",
    "GBP": "Reino Unido",
    "JPY": "Japao",
    "CNY": "China",
}

# Traducoes estaticas de indicadores (nao depende de API). Chaves mais longas
# primeiro para evitar substituicoes parciais (ex: "CPI" dentro de "Core CPI").
TRADUCOES_BASE = dict(sorted({
    "Federal Funds Rate": "Taxa de Juros do Fed (FOMC)",
    "FOMC Statement": "Comunicado do FOMC",
    "FOMC Press Conference": "Coletiva de Imprensa do FOMC",
    "Core CPI": "Inflacao CPI Nucleo",
    "CPI": "Inflacao CPI",
    "PPI": "Inflacao PPI",
    "GDP": "PIB",
    "Nonfarm Payrolls": "Payroll (Nao Agricolas)",
    "Unemployment Rate": "Taxa de Desemprego",
    "Retail Sales": "Vendas no Varejo",
    "Industrial Production": "Producao Industrial",
    "Trade Balance": "Balanca Comercial",
    "Crude Oil Inventories": "Estoques de Petroleo",
    "Consumer Confidence": "Confianca do Consumidor",
    "ISM Manufacturing PMI": "Indice PMI Industrial (ISM)",
    "ISM Services PMI": "Indice PMI de Servicos (ISM)",
    "Existing Home Sales": "Vendas de Casas Usadas",
    "New Home Sales": "Vendas de Casas Novas",
    "Building Permits": "Licencas de Construcao",
    "Housing Starts": "Iniciacoes de Construcao",
    "Durable Goods": "Bens Duraveis",
    "Factory Orders": "Pedidos de Fabrica",
    "BOE Gov Bailey Speaks": "Governador do BOE (Bailey) Fala",
    "ECB": "BCE",
    "Speaks": "Fala",
}.items(), key=lambda kv: len(kv[0]), reverse=True))

# Expressao unica (uma passagem) para evitar substituicao em cascata
# (ex: "Core CPI" nao vira "Inflacao Inflacao CPI Nucleo").
_TRADUCOES_RE = re.compile("|".join(re.escape(k) for k in TRADUCOES_BASE))

TERMOS_ALTO_IMPACTO = ["pib", "cpi", "ipca", "selic", "copom", "fed", "banco central",
                       "payroll", "nao agrícolas", "decisao de juros", "fomc",
                       "inflacao", "balança comercial"]
TERMOS_MEDIO_IMPACTO = ["vendas no varejo", "producao industrial", "desemprego",
                        "emprego", "caged", "confianca", "pmi", "estoques de petroleo"]
TERMOS_BRL = ["copom", "selic", "ipca", "igp-m", "ibc-br", "boletim focus",
              "vendas no varejo", "volume de servicos", "producao industrial",
              "caged", "balanca comercial", "arcabouco", "leilao do tesouro",
              "divida publica", "resultado primario", "receita federal"]

# Feeds RSS financeiros brasileiros (cada um e isolado por try/except).
FEEDS_RSS_BRASIL = [
    "https://www.infomoney.com.br/feed/",
    "https://br.investing.com/rss/news.rss",
]

# Feeds RSS de mercado global para o rastreador de noticias.
FEEDS_RSS_MERCADO = [
    "https://g1.globo.com/dynamo/economia/rss2.xml",
    "https://finance.yahoo.com/rss/",
    "https://www.cnnbrasil.com.br/business/feed/",
]

# Arquivo com fontes de noticias adicionadas pelo usuario.
FONTE_NOTICIAS_PATH = BASE_DIR / "fontes_noticias.json"

# Redes bloqueadas para evitar SSRF ao buscar feeds adicionados pelo usuario.
_PRIVADOS = [
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("fc00::/7"),
]


def _normalizar(texto):
    """Minusculo e sem acentos: 'arcabouco' casa com 'arcabouco', 'nao' com 'nao'."""
    if not texto:
        return ""
    texto = unicodedata.normalize("NFD", str(texto))
    return "".join(c for c in texto if unicodedata.category(c) != "Mn").lower()


# Palavras-chave que impactam a B3 (WIN/WDO), organizadas por vetor de risco.
# A comparacao e sempre normalizada (acentos removidos + caixa baixa).
PALAVRAS_CHAVE_POR_CATEGORIA = {
    "fiscal_congresso": [
        "ajuste fiscal", "congresso", "desidratacao", "arcabouco", "pec", "teto",
        "deficit", "divida", "fazenda", "senado", "camara", "tributos",
    ],
    "juros_inflacao": [
        "copom", "selic", "cdi", "ipca", "focus", "curva de juros",
        "di futuro", "fed", "payroll", "cpi", "pce",
    ],
    "fluxo_geopolitica": [
        "risk-off", "risk-on", "fluxo estrangeiro", "s&p 500", "nasdaq",
        "big techs", "ia", "geopolitica", "guerra", "sancoes", "tarifas",
    ],
    "commodities_b3": [
        "brent", "wti", "petroleo", "minerio de ferro", "aco", "agro", "china",
        "petrobras", "petr4", "vale", "vale3", "bancos", "itub4", "bbas3", "b3sa3",
    ],
}


PESOS_CATEGORIA_WIN_WDO = {
    "fiscal_congresso": 3,
    "juros_inflacao": 3,
    "fluxo_geopolitica": 2,
    "commodities_b3": 2,
}


def score_win_wdo(categorias, palavras_chave):
    """Score numerico de relevancia para WIN/WDO.

    Soma os pesos das categorias casadas mais a quantidade de palavras-chave casadas,
    sem perder as notícias de menor score (apenas ordena/destaque).
    """
    total = sum(PESOS_CATEGORIA_WIN_WDO.get(c, 0) for c in (categorias or []))
    total += sum(len(v) for v in (palavras_chave or {}).values())
    return total


def categorias_palavras_chave(texto):
    """Retorna (categorias, {categoria: [palavras casadas]}) que batem no texto normalizado."""
    texto_n = _normalizar(texto)
    categorias = []
    palavras_por_categoria = {}
    for categoria, palavras in PALAVRAS_CHAVE_POR_CATEGORIA.items():
        casadas = [p for p in palavras if _normalizar(p) in texto_n]
        if casadas:
            categorias.append(categoria)
            palavras_por_categoria[categoria] = casadas
    return categorias, palavras_por_categoria


def _marcar_evento(ev):
    """Anexa categorias e palavras-chave casadas ao evento/noticia, sem apagar campos existentes."""
    texto = " ".join(
        filter(None, (ev.get("evento") or ev.get("titulo") or "", ev.get("resumo") or ""))
    )
    categorias, palavras = categorias_palavras_chave(texto)
    ev["categorias"] = categorias
    ev["palavras_chave"] = palavras
    ev["score_win_wdo"] = score_win_wdo(categorias, palavras)
    return ev


def _buscar_feed(url):
    """Busca e parseia um feed RSS com timeout curto; cada chamada e isolada pelo chamador."""
    resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
    resp.raise_for_status()
    return feedparser.parse(resp.content)


def _url_seguro(url):
    """Valida esquema e destino da URL para evitar requisicoes a locais/privados (SSRF).

    Rejeita credenciais embutidas (usuario:senha@host), normaliza o hostname
    (minusculo, sem ponto final) e verifica TODOS os IPs resolvidos pelo DNS contra
    redes privadas/loopback/link-local, nao apenas o primeiro retorno do DNS.
    """
    try:
        partes = urlparse(url.strip())
        if partes.scheme not in ("http", "https"):
            return False
        netloc = partes.netloc or ""
        if "@" in netloc:
            return False
        host = partes.hostname
        if not host:
            return False
        host = host.rstrip(".").lower()
        if not host:
            return False
        for _familia, _tipo, _proto, _canon, sockaddr in socket.getaddrinfo(host, None):
            try:
                endereco = ipaddress.ip_address(sockaddr[0])
            except Exception:
                continue
            if any(endereco in rede for rede in _PRIVADOS):
                return False
        return True
    except Exception:
        return False

ORDEM_IMPACTO = {"***": 3, "**": 2, "*": 1}
ESTRELAS_RICH = {"***": "[yellow]***[/yellow]",
                 "**": "[yellow]**[/yellow]",
                 "*": "[dim]*[/dim]"}


def _carregar_json(caminho, padrao):
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except Exception:
        return padrao


def _salvar_json(caminho, dados):
    try:
        caminho.write_text(json.dumps(dados, indent=2, ensure_ascii=False),
                           encoding="utf-8")
    except Exception:
        pass


def _carregar_dicionario():
    return _carregar_json(DICIONARIO_PATH, {})


def _salvar_dicionario(dicionario):
    _salvar_json(DICIONARIO_PATH, dicionario)


def _para_brt(iso_str):
    """Converte uma data ISO (com offset) para America/Sao_Paulo."""
    try:
        return datetime.fromisoformat(iso_str).astimezone(BR_TZ)
    except Exception:
        return None


def _hoje_brt():
    return datetime.now(BR_TZ).date()


def _classificar_impacto(titulo, impacto_ff=None):
    """Retorna '***' / '**' / '*' com base na fonte e palavras-chave."""
    if impacto_ff:
        i = str(impacto_ff).lower()
        if i == "high":
            return "***"
        if i == "medium":
            return "**"
        if i == "low":
            return "*"
    texto = (titulo or "").lower()
    if any(t in texto for t in TERMOS_ALTO_IMPACTO):
        return "***"
    if any(t in texto for t in TERMOS_MEDIO_IMPACTO):
        return "**"
    return "*"


def _titulos_semelhantes(t1, t2, limiar=0.72):
    if not t1 or not t2:
        return False
    if t1.lower() == t2.lower():
        return True
    return SequenceMatcher(None, t1.lower(), t2.lower()).ratio() >= limiar


# ---------------------------------------------------------------------------
# Fontes
# ---------------------------------------------------------------------------

def buscar_forex_factory():
    """Fonte 1: Forex Factory JSON da semana (indicadores globais)."""
    fonte = "Forex Factory"
    eventos = []
    try:
        resp = requests.get(
            "https://nfs.faireconomy.media/ff_calendar_thisweek.json",
            headers=HEADERS, timeout=TIMEOUT,
        )
        resp.raise_for_status()
        itens = resp.json()
    except Exception:
        return eventos, f"{fonte} (offline)"

    hoje = _hoje_brt()
    for item in itens:
        dt = _para_brt(item.get("date", ""))
        if not dt or dt.date() != hoje:
            continue
        moeda = (item.get("country") or "").upper()
        if moeda not in MOEDAS:
            continue
        ev = {
            "horario": dt.strftime("%H:%M"),
            "moeda": moeda,
            "pais": MOEDAS[moeda],
            "evento": item.get("title") or "",
            "importancia": _classificar_impacto(item.get("title", ""),
                                                item.get("impact")),
            "forecast": item.get("forecast") or "-",
            "previous": item.get("previous") or "-",
            "actual": item.get("actual") or "-",
            "fonte": fonte,
        }
        _marcar_evento(ev)
        eventos.append(ev)
    return eventos, f"{fonte} ({len(eventos)})"


def buscar_tradingview():
    """Fonte 2: TradingView Calendar (paises BR,US,EU,GB,JP,CN). Pode bloquear."""
    fonte = "TradingView"
    eventos = []
    hoje = datetime.now(BR_TZ)
    params = {
        "from": hoje.strftime("%Y-%m-%d"),
        "to": (hoje + timedelta(days=1)).strftime("%Y-%m-%d"),
        "countries": "BR,US,EU,GB,JP,CN",
    }
    try:
        resp = requests.get("https://economic-calendar.tradingview.com/events",
                            params=params, headers=HEADERS, timeout=TIMEOUT)
        resp.raise_for_status()
        dados = resp.json()
    except Exception:
        return eventos, f"{fonte} (offline/bloqueado)"

    lista = dados if isinstance(dados, list) else \
        (dados.get("events") or dados.get("result") or [])
    hoje_date = hoje.date()
    for item in lista:
        try:
            titulo = item.get("title") or item.get("event") or ""
            moeda = (item.get("country") or item.get("currency") or "").upper()
            if moeda not in MOEDAS:
                continue
            dt = _para_brt(item.get("date") or item.get("event_time") or "")
            if not dt or dt.date() != hoje_date:
                continue
            ev = {
                "horario": dt.strftime("%H:%M"),
                "moeda": moeda,
                "pais": MOEDAS[moeda],
                "evento": titulo,
                "importancia": _classificar_impacto(titulo,
                                                    item.get("impact")),
                "forecast": item.get("forecast") or item.get("previsao") or "-",
                "previous": item.get("previous") or item.get("anterior") or "-",
                "actual": item.get("actual") or item.get("atual") or "-",
                "fonte": fonte,
            }
            _marcar_evento(ev)
            eventos.append(ev)
        except Exception:
            continue
    return eventos, f"{fonte} ({len(eventos)})"


def buscar_rss_brasil():
    """Fonte 3: feeds RSS financeiros brasileiros (garantia extra BRL)."""
    fonte = "RSS Brasil"
    eventos = []
    hoje = _hoje_brt()
    for url in [u for u in FEEDS_RSS_BRASIL if _url_seguro(u)]:
        try:
            feed = _buscar_feed(url)
            for entry in feed.entries[:12]:
                titulo = entry.get("title") or ""
                texto = titulo.lower()
                if not any(t in texto for t in TERMOS_BRL):
                    continue
                dt = None
                bruto = entry.get("published") or entry.get("updated") or ""
                if bruto:
                    try:
                        dt = parsedate_to_datetime(bruto)
                        if dt.tzinfo is None:
                            dt = dt.replace(tzinfo=timezone.utc)
                        dt = dt.astimezone(BR_TZ)
                    except Exception:
                        dt = None
                if not dt and entry.get("published_parsed"):
                    try:
                        sp = entry["published_parsed"]
                        dt = datetime(*sp[:6], tzinfo=timezone.utc).astimezone(BR_TZ)
                    except Exception:
                        dt = None
                if not dt or dt.date() != hoje:
                    continue
                ev = {
                    "horario": dt.strftime("%H:%M"),
                    "moeda": "BRL",
                    "pais": MOEDAS["BRL"],
                    "evento": titulo,
                    "importancia": _classificar_impacto(titulo),
                    "forecast": "-",
                    "previous": "-",
                    "fonte": f"{fonte}",
                    "resumo": entry.get("summary") or "",
                }
                _marcar_evento(ev)
                eventos.append(ev)
        except Exception:
            continue
    return eventos, f"{fonte} ({len(eventos)})"


def carregar_fontes_noticias():
    """Carrega URLs de fontes de noticias salvas pelo usuario."""
    return _carregar_json(FONTE_NOTICIAS_PATH, [])


def salvar_fontes_noticias(fontes):
    """Salva URLs de fontes de noticias do usuario."""
    _salvar_json(FONTE_NOTICIAS_PATH, fontes)


def rastrear_noticias_mercado(fontes_extras=None):
    """Varre feeds RSS de mercado (G1, Yahoo, CNN Brasil e URLs extras).

    Retorna lista de dicts: {titulo, link, fonte, data}. Cada fonte e isolada
    por try/except para nao travar o rastreador quando uma cai.
    """
    noticias = []
    urls = [u for u in list(FEEDS_RSS_MERCADO) + (fontes_extras or []) if _url_seguro(u)]
    for url in urls:
        try:
            feed = _buscar_feed(url)
            try:
                nome_feed = feed.feed.get("title", "") or url
            except Exception:
                nome_feed = url
            for entry in feed.entries[:8]:
                noticia = {
                    "titulo": entry.get("title", "") or "",
                    "link": entry.get("link", "") or "",
                    "fonte": nome_feed,
                    "data": entry.get("published") or entry.get("updated") or "",
                    "resumo": entry.get("summary") or "",
                }
                _marcar_evento(noticia)
                noticias.append(noticia)
        except Exception:
            continue
    noticias.sort(key=lambda n: n.get("score_win_wdo", 0), reverse=True)
    return noticias


# ---------------------------------------------------------------------------
# Deduplicacao
# ---------------------------------------------------------------------------

def _mesmo_evento(e1, e2):
    if e1["moeda"] != e2["moeda"] or e1["horario"] != e2["horario"]:
        return False
    return _titulos_semelhantes(e1["evento"], e2["evento"])


def deduplicar(eventos):
    """Une eventos iguais (mesma moeda + horario + titulo similar).

    Combina os nomes das fontes e preserva projecao/anterior preenchidos.
    """
    grupos = []
    for ev in eventos:
        for grupo in grupos:
            if _mesmo_evento(grupo[0], ev):
                grupo.append(ev)
                break
        else:
            grupos.append([ev])

    resultado = []
    for grupo in grupos:
        base = dict(grupo[0])
        fontes = sorted({g["fonte"] for g in grupo})
        base["fonte"] = " + ".join(fontes)
        for g in grupo[1:]:
            if base.get("forecast") in (None, "-") and g.get("forecast") not in (None, "-"):
                base["forecast"] = g["forecast"]
            if base.get("previous") in (None, "-") and g.get("previous") not in (None, "-"):
                base["previous"] = g["previous"]
            if ORDEM_IMPACTO.get(g["importancia"], 0) > ORDEM_IMPACTO.get(base["importancia"], 0):
                base["importancia"] = g["importancia"]
        resultado.append(base)
    resultado.sort(key=lambda e: (e["moeda"], e["horario"], e["evento"]))
    return resultado


# ---------------------------------------------------------------------------
# Traducao com memoria
# ---------------------------------------------------------------------------

def _aplicar_traducoes(titulo, dicionario):
    if not titulo:
        return "-"
    if titulo in dicionario:
        return dicionario[titulo]
    return _TRADUCOES_RE.sub(lambda m: TRADUCOES_BASE[m.group(0)], titulo)


def _traduzir_lote_com_gemini(termos, api_key):
    """Traduz varios termos de uma unica vez via Gemini (economiza chamadas)."""
    if not api_key or not termos:
        return {}
    try:
        from google import genai
        client = genai.Client(api_key=api_key)
        lista = json.dumps(sorted(termos), ensure_ascii=False)
        prompt = (
            "Traduza para o portugues financeiro natural os seguintes termos de "
            "calendario economico. Responda APENAS com um objeto JSON mapeando "
            "cada termo original (em ingles) para a traducao em portugues. "
            "Nao misture ingles e portugues. Termos: " + lista
        )
        resp = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=prompt,
            config=genai.types.GenerateContentConfig(
                temperature=0.1, max_output_tokens=1500,
            ),
        )
        texto = (resp.text or "{}").strip()
        texto = re.sub(r"^```(?:json)?\s*", "", texto)
        texto = re.sub(r"\s*```$", "", texto)
        return json.loads(texto)
    except Exception:
        return {}


def traduzir_eventos(eventos, dicionario, api_key):
    """Traduz todos os titulos para portugues, enriquecendo o dicionario."""
    pendentes = set()
    for ev in eventos:
        bruto = ev.get("evento_bruto") or ev.get("evento") or ""
        ev["evento_bruto"] = bruto
        traduzido = _aplicar_traducoes(bruto, dicionario)
        ev["evento"] = traduzido
        # Candidato a Gemini so quando nao ha traducao estatica/memoria.
        if traduzido == bruto and bruto and bruto not in dicionario:
            pendentes.add(bruto)

    if pendentes and api_key:
        novas = _traduzir_lote_com_gemini(pendentes, api_key)
        if novas:
            dicionario.update(novas)
            _salvar_dicionario(dicionario)
            for ev in eventos:
                bruto = ev.get("evento_bruto", "")
                if bruto in novas:
                    ev["evento"] = novas[bruto]


# ---------------------------------------------------------------------------
# Orquestracao
# ---------------------------------------------------------------------------

def data_por_extenso(dt):
    DIAS = ["segunda-feira", "terca-feira", "quarta-feira", "quinta-feira",
            "sexta-feira", "sabado", "domingo"]
    MESES = ["janeiro", "fevereiro", "marco", "abril", "maio", "junho",
             "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]
    return f"{DIAS[dt.weekday()]}, {dt.day} de {MESES[dt.month - 1]} de {dt.year}"


def coletar_agenda_do_dia(api_key=None):
    """Coleta, deduplica, traduz e cataloga a agenda economica do dia.

    Retorna:
        {"data_extenso": str,
         "fontes_consultadas": [str, ...],
         "total_eventos": int,
         "eventos": [{horario, moeda, pais, evento, importancia, forecast,
                      previous, fonte}, ...]}
    """
    hoje = _hoje_brt()
    fontes_consultadas = []
    brutas = []

    for buscador in (buscar_forex_factory, buscar_tradingview, buscar_rss_brasil):
        try:
            eventos, status = buscador()
        except Exception:
            eventos, status = [], "fonte (erro)"
        brutas.extend(eventos)
        fontes_consultadas.append(status)

    # Marca o bruto antes de traduzir (para o dicionario de memoria).
    for ev in brutas:
        ev["evento_bruto"] = ev.get("evento")

    unicos = deduplicar(brutas)
    dicionario = _carregar_dicionario()
    traduzir_eventos(unicos, dicionario, api_key)

    return {
        "data_extenso": data_por_extenso(hoje),
        "fontes_consultadas": fontes_consultadas,
        "total_eventos": len(unicos),
        "eventos": unicos,
    }


def para_formato_legado(eventos):
    """Converte eventos do agente para o formato legado do console."""
    legado = []
    for ev in eventos:
        legado.append({
            "horario": ev["horario"],
            "pais": ev["moeda"],
            "evento": ev["evento"],
            "estrelas": ESTRELAS_RICH.get(ev["importancia"], "[dim]*[/dim]"),
            "forecast": ev["forecast"],
            "previous": ev["previous"],
            "moeda": ev["moeda"],
            "fonte": ev["fonte"],
            "importancia": ev["importancia"],
            "actual": ev.get("actual", "-"),
            "score_win_wdo": ev.get("score_win_wdo", 0),
            "categorias": ev.get("categorias", []),
            "palavras_chave": ev.get("palavras_chave", {}),
        })
    return legado
