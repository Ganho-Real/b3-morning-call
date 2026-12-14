"""Placar determinístico de viés WIN/WDO do Morning Call B3.

Módulo PURO (só stdlib): sem Streamlit, sem rede, sem relógio próprio.
Recebe o payload do pano (ou só o dict de cotações) e devolve um dict
serializável em JSON com score WIN e score WDO de -100 a +100.

Como funciona
-------------
Para cada ativo da tabela FATORES:

1. A variação percentual do dia é normalizada com tanh(variação/escala).
   A escala é a variação "típica de um dia movimentado" daquela classe de
   ativo: variação igual à escala vale tanh(1) ~= 0,76 do impacto máximo
   do fator; variação extrema satura perto de 1 em vez de dominar o
   placar sozinha.
2. O sinal normalizado é multiplicado pelo peso do ativo para WIN e para
   WDO. O SINAL JÁ ESTÁ NO PESO: peso negativo significa "esse ativo
   subindo empurra o score para baixo" (ex.: VIX subindo é ruim para o
   WIN e bom para o WDO).
3. Score = 100 * soma(peso * sinal) / soma(|peso| dos ativos presentes).
   Ou seja, média ponderada renormalizada só com o que foi coletado, e a
   contribuição de cada ativo (em pontos) soma exatamente o score —
   dá para mostrar na tela o porquê do número.

Cobertura = fração do peso total que estava presente na coleta. Com
cobertura abaixo de 40% o rótulo vira "dados insuficientes" (o número
continua visível, mas não deve ser tratado como viés).

Limitações assumidas (v1): a coleta não tem WIN/WDO/Ibovespa/dólar/DI
reais — o placar é feito de proxies globais. ADRs/EWZ na pré-abertura
podem refletir o fechamento de ontem nos EUA. Os pesos são um ponto de
partida documentado, para ajustar depois de medir o acerto contra a
abertura real.
"""
import math
import re
import unicodedata

VERSAO_PESOS = 1

# Cobertura mínima (fração do peso total presente) para o rótulo valer.
COBERTURA_MINIMA = 0.40

# Tabela de fatores: nome EXATO do ativo em ATIVOS (morning_call_ai.py)
# -> (peso_win, peso_wdo, escala_percentual, justificativa curta)
#
# Leitura dos sinais:
# - Futuros dos EUA, bolsas globais, EWZ/ADRs e commodities subindo =
#   apetite a risco: positivo para WIN, negativo para WDO (real tende a
#   valorizar).
# - VIX, DXY e US10Y subindo = aversão a risco / dólar forte: negativo
#   para WIN, positivo para WDO.
# - USDMXN/USDZAR subindo = moedas emergentes fracas; o real costuma
#   acompanhar: negativo para WIN, positivo para WDO. Peso relevante no
#   WDO porque é o proxy mais direto de pressão cambial emergente.
# - Ouro é ambíguo (refúgio, mas também cai com dólar forte): peso
#   pequeno, só como termômetro fraco de aversão a risco.
# - Bitcoin entra como termômetro de liquidez/apetite a risco global,
#   com escala larga porque oscila muito mais que o resto.
FATORES = {
    # Futuros EUA & volatilidade — o vetor externo mais importante p/ WIN.
    "S&P 500 Futuro": (18, -8, 0.5, "principal termômetro de risco global"),
    "Nasdaq 100 Futuro": (10, -4, 0.5, "risco global, viés tech"),
    "Índice VIX (Medo)": (-12, 10, 5.0, "medo sobe, bolsa cai e dólar sobe"),
    "Russell 2000 Futuro": (5, -2, 0.5, "apetite a risco doméstico EUA"),
    # Commodities — Brasil é exportador; Brent pesa via Petrobras/índice.
    "Petróleo Brent": (6, -4, 1.2, "petróleo ajuda Petrobras e o real"),
    "Petróleo WTI": (3, -2, 1.2, "confirma o Brent, peso menor p/ não duplicar"),
    "Ouro": (-2, 1, 0.8, "refúgio ambíguo: peso pequeno de propósito"),
    # Juros & moedas — o vetor mais importante p/ WDO.
    "Índice DXY (Dólar Global)": (-10, 18, 0.3, "dólar global forte pressiona o WDO"),
    "US 10Y (Treasury EUA)": (-8, 12, 1.5, "juro longo EUA sobe, sai dinheiro de emergentes"),
    "Dólar vs Peso Mexicano": (-5, 10, 0.5, "proxy de pressão cambial emergente"),
    "Dólar vs Rand Sul-Africano": (-3, 6, 0.5, "idem, segundo termômetro emergente"),
    # Ásia & Europa — pano de fundo do humor global, peso moderado.
    "Nikkei 225 (Japão)": (3, -1.5, 0.7, "humor da Ásia"),
    "Hang Seng (Hong Kong)": (3, -1.5, 0.7, "humor da Ásia/China"),
    "DAX (Alemanha)": (4, -2, 0.7, "humor da Europa"),
    "FTSE 100 (Reino Unido)": (2, -1, 0.7, "humor da Europa, peso menor"),
    "Xangai Composite (China)": (3, -1.5, 0.7, "China importa do Brasil"),
    "Euro Stoxx 50": (4, -2, 0.7, "humor da Europa"),
    # ADRs Brasil — o proxy mais direto do índice, mas pode estar
    # defasado (fechamento de ontem) na pré-abertura.
    "Vale (ADR NYSE)": (8, -5, 1.0, "peso grande no Ibovespa"),
    "Petrobras (ADR NYSE)": (7, -5, 1.0, "peso grande no Ibovespa"),
    "EWZ (ETF Brasil EUA)": (14, -10, 1.0, "proxy mais direto de Brasil lá fora"),
    # Cripto — termômetro de liquidez, escala larga.
    "Bitcoin (USD)": (4, -2, 2.0, "apetite a risco/liquidez global"),
}


def _numero(valor):
    """Converte para float finito; devolve None se não for número válido."""
    if isinstance(valor, bool) or valor is None:
        return None
    try:
        n = float(valor)
    except (TypeError, ValueError):
        return None
    if math.isnan(n) or math.isinf(n):
        return None
    return n


def _rotulo(score, cobertura, ativo):
    """Rótulo textual do score; ativo é 'WIN' ou 'WDO'."""
    if cobertura < COBERTURA_MINIMA:
        return "dados insuficientes"
    if ativo == "WDO":
        if score >= 40:
            return "dólar em alta forte"
        if score >= 15:
            return "dólar em alta moderada"
        if score > -15:
            return "neutro/indefinido"
        if score > -40:
            return "dólar em baixa moderada"
        return "dólar em baixa forte"
    if score >= 40:
        return "alta forte"
    if score >= 15:
        return "alta moderada"
    if score > -15:
        return "neutro/indefinido"
    if score > -40:
        return "baixa moderada"
    return "baixa forte"


def _extrair_cotacoes(payload_ou_cotacoes):
    """Aceita o payload completo ou só o dict de cotações.

    Devolve (dict nome -> variação, timestamp_ou_None). O dict de
    cotações do pano é {categoria: {nome: {...}}}; também aceita o
    formato achatado {nome: {...}} ou {nome: variação}.
    """
    timestamp = None
    cotacoes = payload_ou_cotacoes
    if isinstance(payload_ou_cotacoes, dict) and "cotacoes" in payload_ou_cotacoes:
        cotacoes = payload_ou_cotacoes.get("cotacoes") or {}
        timestamp = (
            payload_ou_cotacoes.get("timestamp_iso")
            or payload_ou_cotacoes.get("data_hora_brasilia")
        )
    variacoes = {}
    if not isinstance(cotacoes, dict):
        return variacoes, timestamp
    for chave, valor in cotacoes.items():
        if isinstance(valor, dict) and "variacao_percentual" in valor:
            variacoes[chave] = _numero(valor.get("variacao_percentual"))
        elif isinstance(valor, dict):
            # Categoria: {nome: {ticker, ultimo_preco, variacao_percentual}}
            for nome, item in valor.items():
                if isinstance(item, dict):
                    variacoes[nome] = _numero(item.get("variacao_percentual"))
                else:
                    variacoes[nome] = _numero(item)
        else:
            variacoes[chave] = _numero(valor)
    return variacoes, timestamp


def calcular_placar(payload_ou_cotacoes):
    """Calcula o placar determinístico a partir do payload ou das cotações.

    Retorna dict serializável em JSON:
    {versao_pesos, calculado_em, score_win, score_wdo, rotulo_win,
     rotulo_wdo, cobertura, cobertura_win, cobertura_wdo,
     ativos_presentes, ativos_total, contribuicoes: [...]}
    Cada contribuição: {ativo, variacao_percentual, contribuicao_win,
    contribuicao_wdo} em pontos, ordenada por impacto absoluto no WIN
    (desempate pelo WDO). A soma das contribuições é o score.
    """
    variacoes, timestamp = _extrair_cotacoes(payload_ou_cotacoes)

    peso_total_win = sum(abs(p[0]) for p in FATORES.values())
    peso_total_wdo = sum(abs(p[1]) for p in FATORES.values())
    peso_presente_win = 0.0
    peso_presente_wdo = 0.0
    brutos = []  # (nome, variação, peso_win*sinal, peso_wdo*sinal)

    for nome, (peso_win, peso_wdo, escala, _just) in FATORES.items():
        var = variacoes.get(nome)
        if var is None:
            continue
        sinal = math.tanh(var / escala)
        brutos.append((nome, var, peso_win * sinal, peso_wdo * sinal))
        peso_presente_win += abs(peso_win)
        peso_presente_wdo += abs(peso_wdo)

    cobertura_win = peso_presente_win / peso_total_win if peso_total_win else 0.0
    cobertura_wdo = peso_presente_wdo / peso_total_wdo if peso_total_wdo else 0.0

    contribuicoes = []
    score_win = 0.0
    score_wdo = 0.0
    for nome, var, bruto_win, bruto_wdo in brutos:
        contrib_win = 100.0 * bruto_win / peso_presente_win if peso_presente_win else 0.0
        contrib_wdo = 100.0 * bruto_wdo / peso_presente_wdo if peso_presente_wdo else 0.0
        score_win += contrib_win
        score_wdo += contrib_wdo
        contribuicoes.append({
            "ativo": nome,
            "variacao_percentual": round(var, 4),
            "contribuicao_win": round(contrib_win, 2),
            "contribuicao_wdo": round(contrib_wdo, 2),
        })
    contribuicoes.sort(
        key=lambda c: (abs(c["contribuicao_win"]), abs(c["contribuicao_wdo"])),
        reverse=True,
    )

    score_win = round(max(-100.0, min(100.0, score_win)), 1)
    score_wdo = round(max(-100.0, min(100.0, score_wdo)), 1)

    return {
        "versao_pesos": VERSAO_PESOS,
        "calculado_em": timestamp,
        "score_win": score_win,
        "score_wdo": score_wdo,
        "rotulo_win": _rotulo(score_win, cobertura_win, "WIN"),
        "rotulo_wdo": _rotulo(score_wdo, cobertura_wdo, "WDO"),
        # Cobertura geral = a menor das duas (leitura conservadora).
        "cobertura": round(min(cobertura_win, cobertura_wdo), 4),
        "cobertura_win": round(cobertura_win, 4),
        "cobertura_wdo": round(cobertura_wdo, 4),
        "ativos_presentes": len(brutos),
        "ativos_total": len(FATORES),
        "contribuicoes": contribuicoes,
    }


def obter_ou_calcular(dados):
    """Placar do pano: usa o gravado se existir e for válido; senão calcula.

    Assim panos antigos (sem placar_vies) também exibem o placar, pois o
    cálculo é puro e usa as cotações já salvas no pano.
    """
    if isinstance(dados, dict):
        gravado = dados.get("placar_vies")
        if (
            isinstance(gravado, dict)
            and _numero(gravado.get("score_win")) is not None
            and _numero(gravado.get("score_wdo")) is not None
            and isinstance(gravado.get("contribuicoes"), list)
        ):
            return gravado
    return calcular_placar(dados or {})


def resumo_textual(placar):
    """Resumo curto do placar, para contexto do LLM e para a UI."""
    if not isinstance(placar, dict):
        return "Placar determinístico indisponível."
    cobertura_pct = round(100 * (placar.get("cobertura") or 0))
    linhas = [
        "Placar determinístico (regras fixas, sem IA; pesos v"
        f"{placar.get('versao_pesos', VERSAO_PESOS)}): "
        f"WIN {placar.get('score_win', 0):+.1f} ({placar.get('rotulo_win', '-')}), "
        f"WDO {placar.get('score_wdo', 0):+.1f} ({placar.get('rotulo_wdo', '-')}), "
        f"cobertura {cobertura_pct}% dos fatores."
    ]
    contribs = placar.get("contribuicoes") or []
    if contribs:
        top = contribs[:4]
        linhas.append(
            "Maiores contribuições p/ WIN: "
            + ", ".join(
                f"{c['ativo']} {c['contribuicao_win']:+.1f} pts "
                f"(var. {c['variacao_percentual']:+.2f}%)"
                for c in top
            )
            + "."
        )
    linhas.append(
        "Use como referência quantitativa para confrontar com a sua leitura; "
        "se divergir, explique o motivo (notícia, agenda, dado defasado)."
    )
    return "\n".join(linhas)


def _sem_acento(texto):
    decomposto = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in decomposto if not unicodedata.combining(c)).lower()


# Padrões explícitos de viés. O parecer do analista segue o formato
# "MINI INDICE (WIN): VIES DE ALTA" / "MINI DOLAR (WDO): VIES DE BAIXA",
# então a extração é conservadora: só aceita direção declarada perto do
# nome do ativo, na mesma linha. Sem padrão claro -> None.
_DIRECOES = {
    "alta": "alta",
    "baixa": "baixa",
    "lateral": "neutro",
    "neutro": "neutro",
    "neutra": "neutro",
    "indefinido": "neutro",
}
_PADRAO_WIN = re.compile(
    r"(?:mini\s*indice|mini\s*índice|\bwin\b|ibovespa|indice)"
    r"[^.\n]{0,40}?\b(?:vies|viés|tendencia|tendência)?\s*(?:de\s+)?"
    r"(alta|baixa|lateral|neutro|neutra|indefinido)\b"
)
_PADRAO_WDO = re.compile(
    r"(?:mini\s*dolar|mini\s*dólar|\bwdo\b|dolar|dólar)"
    r"[^.\n]{0,40}?\b(?:vies|viés|tendencia|tendência)?\s*(?:de\s+)?"
    r"(alta|baixa|lateral|neutro|neutra|indefinido)\b"
)


def _extrair_direcao(texto_normalizado, padrao):
    achados = {_DIRECOES[m.group(1)] for m in padrao.finditer(texto_normalizado)}
    # Só devolve se houver exatamente uma direção declarada; texto
    # contraditório ou sem padrão explícito -> None (não inventa).
    if len(achados) == 1:
        return achados.pop()
    return None


def extrair_vies_parecer(texto):
    """Extrai o viés declarado no parecer do LLM: {'win':..., 'wdo':...}.

    Valores: 'alta', 'baixa', 'neutro' ou None quando não há declaração
    explícita e consistente no texto.
    """
    if not texto or not isinstance(texto, str):
        return {"win": None, "wdo": None}
    normalizado = _sem_acento(texto)
    return {
        "win": _extrair_direcao(normalizado, _PADRAO_WIN),
        "wdo": _extrair_direcao(normalizado, _PADRAO_WDO),
    }


def _sinal_score(score):
    if score is None:
        return None
    if score >= 15:
        return "alta"
    if score <= -15:
        return "baixa"
    return "neutro"


def comparar_com_parecer(placar, texto_parecer):
    """Compara placar x viés declarado pela IA, por ativo.

    Retorna {'win': {...}, 'wdo': {...}} com status em:
    - 'divergencia': sinais opostos (alta x baixa) com |score| >= 15;
    - 'convergencia': mesmo sinal (inclui neutro x neutro);
    - 'inconclusivo': o resto (IA não declarou, score fraco, ou um lado
      neutro e o outro direcional).
    """
    vies_ia = extrair_vies_parecer(texto_parecer)
    resultado = {}
    for ativo, chave_score in (("win", "score_win"), ("wdo", "score_wdo")):
        score = _numero((placar or {}).get(chave_score))
        sinal_placar = _sinal_score(score)
        sinal_ia = vies_ia.get(ativo)
        if sinal_ia is None or sinal_placar is None:
            status = "inconclusivo"
        elif {sinal_placar, sinal_ia} == {"alta", "baixa"}:
            status = "divergencia"
        elif sinal_placar == sinal_ia:
            status = "convergencia"
        else:
            status = "inconclusivo"
        resultado[ativo] = {
            "status": status,
            "sinal_placar": sinal_placar,
            "sinal_ia": sinal_ia,
            "score": score,
        }
    return resultado
