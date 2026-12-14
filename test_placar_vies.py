"""Testes do placar determinístico de viés (unittest, só stdlib).

Rodar: python -m unittest test_placar_vies -v
"""
import json
import unittest

from placar_vies import (
    FATORES,
    calcular_placar,
    comparar_com_parecer,
    extrair_vies_parecer,
    obter_ou_calcular,
    resumo_textual,
)


def payload(variacoes):
    """Monta payload no formato do pano a partir de {nome: variação}."""
    cotacoes = {"Categoria": {}}
    for nome, var in variacoes.items():
        cotacoes["Categoria"][nome] = {
            "ticker": "X",
            "ultimo_preco": 100.0,
            "variacao_percentual": var,
        }
    return {"timestamp_iso": "2026-12-14T08:47:00-03:00", "cotacoes": cotacoes}


def cenario_risk_on():
    return {
        "S&P 500 Futuro": 0.8,
        "Nasdaq 100 Futuro": 1.0,
        "Índice VIX (Medo)": -6.0,
        "Russell 2000 Futuro": 0.7,
        "Petróleo Brent": 1.5,
        "Petróleo WTI": 1.4,
        "Ouro": -0.3,
        "Índice DXY (Dólar Global)": -0.4,
        "US 10Y (Treasury EUA)": -1.8,
        "Dólar vs Peso Mexicano": -0.6,
        "Dólar vs Rand Sul-Africano": -0.5,
        "Nikkei 225 (Japão)": 0.9,
        "Hang Seng (Hong Kong)": 1.1,
        "DAX (Alemanha)": 0.8,
        "FTSE 100 (Reino Unido)": 0.5,
        "Xangai Composite (China)": 0.6,
        "Euro Stoxx 50": 0.9,
        "Vale (ADR NYSE)": 1.8,
        "Petrobras (ADR NYSE)": 1.6,
        "EWZ (ETF Brasil EUA)": 1.5,
        "Bitcoin (USD)": 3.0,
    }


def cenario_risk_off():
    return {nome: -var for nome, var in cenario_risk_on().items()}


class TestPlacar(unittest.TestCase):
    def test_risk_on_forte(self):
        p = calcular_placar(payload(cenario_risk_on()))
        self.assertGreater(p["score_win"], 40)
        self.assertEqual(p["rotulo_win"], "alta forte")
        self.assertLess(p["score_wdo"], -40)
        self.assertEqual(p["rotulo_wdo"], "dólar em baixa forte")
        self.assertEqual(p["cobertura"], 1.0)
        self.assertEqual(p["ativos_presentes"], len(FATORES))

    def test_risk_off_inverso(self):
        p = calcular_placar(payload(cenario_risk_off()))
        self.assertLess(p["score_win"], -40)
        self.assertEqual(p["rotulo_win"], "baixa forte")
        self.assertGreater(p["score_wdo"], 40)
        self.assertEqual(p["rotulo_wdo"], "dólar em alta forte")

    def test_tudo_zero_neutro(self):
        p = calcular_placar(payload({nome: 0.0 for nome in FATORES}))
        self.assertEqual(p["score_win"], 0.0)
        self.assertEqual(p["score_wdo"], 0.0)
        self.assertEqual(p["rotulo_win"], "neutro/indefinido")
        self.assertEqual(p["rotulo_wdo"], "neutro/indefinido")

    def test_dados_faltando_cobertura_baixa(self):
        p = calcular_placar(payload({"S&P 500 Futuro": 1.0}))
        self.assertLess(p["cobertura"], 0.40)
        self.assertEqual(p["rotulo_win"], "dados insuficientes")
        self.assertEqual(p["rotulo_wdo"], "dados insuficientes")
        # O número continua calculado (não escondido).
        self.assertGreater(p["score_win"], 0)

    def test_sem_dados(self):
        p = calcular_placar({})
        self.assertEqual(p["score_win"], 0.0)
        self.assertEqual(p["score_wdo"], 0.0)
        self.assertEqual(p["cobertura"], 0.0)
        self.assertEqual(p["contribuicoes"], [])

    def test_variacao_extrema_nao_estoura(self):
        extremo = {nome: 500.0 for nome in FATORES}
        p = calcular_placar(payload(extremo))
        self.assertLessEqual(p["score_win"], 100)
        self.assertGreaterEqual(p["score_win"], -100)
        self.assertLessEqual(p["score_wdo"], 100)
        self.assertGreaterEqual(p["score_wdo"], -100)

    def test_um_ativo_extremo_nao_domina(self):
        # Só o Bitcoin explode; o resto fica em zero. O score WIN tem de
        # ficar pequeno (peso do BTC é 4 de 134), não perto de 100.
        variacoes = {nome: 0.0 for nome in FATORES}
        variacoes["Bitcoin (USD)"] = 80.0
        p = calcular_placar(payload(variacoes))
        self.assertLess(abs(p["score_win"]), 10)

    def test_contribuicoes_somam_o_score(self):
        p = calcular_placar(payload(cenario_risk_on()))
        soma_win = sum(c["contribuicao_win"] for c in p["contribuicoes"])
        soma_wdo = sum(c["contribuicao_wdo"] for c in p["contribuicoes"])
        self.assertAlmostEqual(soma_win, p["score_win"], delta=0.5)
        self.assertAlmostEqual(soma_wdo, p["score_wdo"], delta=0.5)

    def test_contribuicoes_ordenadas_por_impacto(self):
        p = calcular_placar(payload(cenario_risk_on()))
        impactos = [abs(c["contribuicao_win"]) for c in p["contribuicoes"]]
        self.assertEqual(impactos, sorted(impactos, reverse=True))

    def test_serializavel_em_json(self):
        p = calcular_placar(payload(cenario_risk_on()))
        texto = json.dumps(p, ensure_ascii=False)
        self.assertIn("score_win", json.loads(texto))

    def test_aceita_so_cotacoes_e_formato_achatado(self):
        p1 = calcular_placar(payload(cenario_risk_on())["cotacoes"])
        p2 = calcular_placar(cenario_risk_on())
        self.assertEqual(p1["score_win"], p2["score_win"])

    def test_variacao_invalida_ignorada(self):
        variacoes = cenario_risk_on()
        variacoes["S&P 500 Futuro"] = None
        variacoes["EWZ (ETF Brasil EUA)"] = "abc"
        p = calcular_placar(payload(variacoes))
        self.assertEqual(p["ativos_presentes"], len(FATORES) - 2)

    def test_obter_ou_calcular_pano_antigo(self):
        dados = payload(cenario_risk_on())  # sem placar_vies gravado
        p = obter_ou_calcular(dados)
        self.assertGreater(p["score_win"], 40)

    def test_obter_ou_calcular_usa_gravado(self):
        gravado = calcular_placar(payload(cenario_risk_on()))
        dados = payload(cenario_risk_off())
        dados["placar_vies"] = gravado
        self.assertEqual(obter_ou_calcular(dados)["score_win"], gravado["score_win"])

    def test_resumo_textual(self):
        texto = resumo_textual(calcular_placar(payload(cenario_risk_on())))
        self.assertIn("WIN", texto)
        self.assertIn("WDO", texto)
        self.assertIn("cobertura 100%", texto)


class TestExtracaoVies(unittest.TestCase):
    def test_formato_do_parecer(self):
        texto = (
            "segunda-feira, 14 de dezembro de 2026, 08h47 de Brasília\n"
            "========================================\n"
            "MINI INDICE (WIN): VIES DE ALTA\n\n"
            "MINI DOLAR (WDO): VIES DE BAIXA\n"
            "========================================\n"
            "Humor global positivo..."
        )
        self.assertEqual(extrair_vies_parecer(texto), {"win": "alta", "wdo": "baixa"})

    def test_lateral_vira_neutro(self):
        texto = "MINI INDICE (WIN): VIES LATERAL\nMINI DOLAR (WDO): VIES DE ALTA"
        self.assertEqual(extrair_vies_parecer(texto), {"win": "neutro", "wdo": "alta"})

    def test_ausente_retorna_none(self):
        self.assertEqual(
            extrair_vies_parecer("Mercado aguarda dados de inflação hoje."),
            {"win": None, "wdo": None},
        )
        self.assertEqual(extrair_vies_parecer(""), {"win": None, "wdo": None})
        self.assertEqual(extrair_vies_parecer(None), {"win": None, "wdo": None})

    def test_contraditorio_retorna_none(self):
        texto = (
            "MINI INDICE (WIN): VIES DE ALTA\n"
            "Revisando: MINI INDICE (WIN): VIES DE BAIXA"
        )
        self.assertIsNone(extrair_vies_parecer(texto)["win"])


class TestDivergencia(unittest.TestCase):
    def test_convergencia(self):
        placar = calcular_placar(payload(cenario_risk_on()))
        texto = "MINI INDICE (WIN): VIES DE ALTA\nMINI DOLAR (WDO): VIES DE BAIXA"
        comp = comparar_com_parecer(placar, texto)
        self.assertEqual(comp["win"]["status"], "convergencia")
        self.assertEqual(comp["wdo"]["status"], "convergencia")

    def test_divergencia(self):
        placar = calcular_placar(payload(cenario_risk_on()))
        texto = "MINI INDICE (WIN): VIES DE BAIXA\nMINI DOLAR (WDO): VIES DE ALTA"
        comp = comparar_com_parecer(placar, texto)
        self.assertEqual(comp["win"]["status"], "divergencia")
        self.assertEqual(comp["wdo"]["status"], "divergencia")

    def test_inconclusivo_sem_parecer(self):
        placar = calcular_placar(payload(cenario_risk_on()))
        comp = comparar_com_parecer(placar, "Sem viés declarado.")
        self.assertEqual(comp["win"]["status"], "inconclusivo")
        self.assertEqual(comp["wdo"]["status"], "inconclusivo")

    def test_inconclusivo_score_fraco(self):
        placar = calcular_placar(payload({nome: 0.0 for nome in FATORES}))
        texto = "MINI INDICE (WIN): VIES DE ALTA\nMINI DOLAR (WDO): VIES DE BAIXA"
        comp = comparar_com_parecer(placar, texto)
        self.assertEqual(comp["win"]["status"], "inconclusivo")
        self.assertEqual(comp["wdo"]["status"], "inconclusivo")


if __name__ == "__main__":
    unittest.main()
