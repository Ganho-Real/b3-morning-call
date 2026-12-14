# Panorama Pré-Abertura B3 (WIN e WDO) — Inteligência Artificial Híbrida

Dashboard de pré-abertura da B3 que combina **Google Gemini** (nuvem) e **Ollama** (local) para monitorar 21 ativos globais, coletar a agenda econômica do dia de múltiplas fontes públicas e gerar o parecer do analista com o viés para o Mini Índice (WIN) e o Mini Dólar (WDO).

## Capturas de Tela do Dashboard

Todas as telas abaixo foram capturadas do servidor Streamlit local (`http://localhost:8501`) em viewport `1440×900`.

### 01 — Visão Geral
Barra superior ao vivo com IBOV/WIN e Dólar Comercial/WDO, KPIs de pré-abertura (S&P 500, Nasdaq 100, DXY, Treasury 10Y, VIX, Ouro) e o mapa-múndi interativo dos ativos.

![Visão Geral](docs/prints/01_visao_geral.png)

### 02 — Ranking
Gráfico de barras horizontais com a variação do dia dos ativos (maior → menor), porcentagem dentro de cada barra e a respectiva tabela de ranking.

![Ranking](docs/prints/02_ranking.png)

### 03 — Agente Rastreador Econômico
Tabela da agenda econômica do dia com eventos traduzidos, projeção/anterior, importância e coluna Fonte. Inclui o radar de notícias RSS com fontes customizáveis pelo usuário, com proteções SSRF e XSS.

![Agente Rastreador Econômico](docs/prints/03_agenda_economica.png)

### 04 — Análise da Inteligência
Placar de viés do Mini Índice (WIN) e Mini Dólar (WDO), editor de prompt do analista na interface, parecer institucional e chat livre contextualizado com o analista de IA.

![Análise da Inteligência](docs/prints/04_parecer_ia.png)

---

## Principais Funcionalidades

- **Monitoramento de 21 ativos globais** agrupados por categoria (futuros EUA, commodities, juros/moedas, Ásia/Europa, ADRs Brasil, cripto), com preço e variação do dia.
- **Agente de Calendário Econômico multi-fonte** (`ag_cal_eco.py`): varre Forex Factory JSON, TradingView Calendar e feeds RSS brasileiros (InfoMoney/Investing BR) com `timeout=8 s` por fonte; deduplica eventos (mesma moeda + horário + título similar), combina fontes e preserva projeção/anterior.
- **Tradução com memória**: títulos traduzidos para português financeiro natural via dicionário estático (`dicionario_traducoes.json`) e lote único pelo Google Gemini (`gemini-3.5-flash-lite`) apenas para termos não mapeados, sem misturar inglês e português.
- **Histórico automático em JSON** (`historico_json/`): cada execução grava um pano (`panorama_YYYY-MM-DD_HH-MM-SS.json`) com data e hora de São Paulo no nome do arquivo e no conteúdo (`data_hora_brasilia`, `dia_semana` e `timestamp_iso` com fuso `-03:00`), cotações, agenda, parecer e fontes consultadas, para a IA não seguir o horário do servidor.
- **Interface de terminal** (`iniciar.py` / `iniciar.bat`): menu interativo que mantém o terminal visível, com saldo ao vivo via MT5 e ordem só após risco PASS + confirmação do usuário.
- **Painel web interativo** (`app_web.py`): dashboard Streamlit em tema dark com mapa-múndi em SVG embutido (sem dependência de CDN), ranking de variação com porcentagem dentro das barras, página de agenda com filtros e página de análise da IA.
- **Mapa-múndi interativo (SVG, zero CDN)**: fundo `#0b0f19`, continentes em `#1e293b` com contorno `#334155`, bolinhas esmeralda (`#10B981`) para alta e coral (`#EF4444`) para queda, posicionadas por latitude/longitude (`x = (lon + 180) × 1000/360`, `y = (90 − lat) × 500/180`). Hover em qualquer linha da lista lateral ou na bolinha cresce a marca, acende um halo de brilho e exibe um tooltip flutuante com País, Ativo, Último Preço e Variação %.
- **Barra de cotações ao vivo** (`app_web.py`, `render_barra_ao_vivo`): três cartões no topo da Visão Geral (IBOV/WIN, Dólar Comercial / WDO e Bitcoin BTC-USD) com preço e variação em tempo real via `yfinance` (com fallback Yahoo Chart e AwesomeAPI), atualizados a cada 30s com `@st.fragment`, status do pregão (09h00–18h25 BRT) e referências EWZ/DXY.
- **Página Análise da Inteligência**: editor de prompt do analista na interface (`st.text_area` + "Salvar Prompt", gravado em `config.json`), parecer institucional e chat livre contextualizado (`st.chat_message` / `st.chat_input`) com Gemini ou Ollama, histórico de conversa por pano de dados.
- **Agente Rastreador Econômico**: calendário multi-fonte + radar de notícias RSS customizáveis (`st.text_input` + "Adicionar Fonte", salvo em `fontes_noticias.json`). Proteções: validação de URL que bloqueia endereços locais/privados/loopback (mitigação SSRF) e escape de títulos com validação de esquema `http/https` nos links renderizados (mitigação XSS).

---

## Tabela de Ativos Monitorados (21 ativos)

| Categoria | Ativo | Ticker |
|---|---|---|
| Futuros EUA & Volatilidade | S&P 500 Futuro | ES=F |
| Futuros EUA & Volatilidade | Nasdaq 100 Futuro | NQ=F |
| Futuros EUA & Volatilidade | Índice VIX (Medo) | ^VIX |
| Futuros EUA & Volatilidade | Russell 2000 Futuro | RTY=F |
| Commodities | Petróleo Brent | BZ=F |
| Commodities | Petróleo WTI | CL=F |
| Commodities | Ouro | GC=F |
| Juros & Moedas Globais | Índice DXY (Dólar Global) | DX-Y.NYB |
| Juros & Moedas Globais | US 10Y (Treasury EUA) | ^TNX |
| Juros & Moedas Globais | Dólar vs Peso Mexicano | USDMXN=X |
| Juros & Moedas Globais | Dólar vs Rand Sul-Africano | USDZAR=X |
| Ásia & Europa | Nikkei 225 (Japão) | ^N225 |
| Ásia & Europa | Hang Seng (Hong Kong) | ^HSI |
| Ásia & Europa | DAX (Alemanha) | ^GDAXI |
| Ásia & Europa | FTSE 100 (Reino Unido) | ^FTSE |
| Ásia & Europa | Xangai Composite (China) | 000001.SS |
| Ásia & Europa | Euro Stoxx 50 | ^STOXX50 |
| ADRs Brasil (Pré-Mercado) | Vale (ADR NYSE) | VALE |
| ADRs Brasil (Pré-Mercado) | Petrobras (ADR NYSE) | PBR |
| ADRs Brasil (Pré-Mercado) | EWZ (ETF Brasil EUA) | EWZ |
| Cripto & Liquidez | Bitcoin (USD) | BTC-USD |

---

## Histórico de Alterações

Registro resumido das alterações nas sessões de 2026-12-11 e 2026-12-12 sobre o dashboard de pré-abertura da B3 (WIN/WDO). Detalhe completo em `HISTORICO_CONSTRUCAO.md`.

### 2026-12-12 (sessão atual)
- `fix: remove indentacao residual no HTML dos cartões ao vivo` — blocos HTML de `st.markdown(unsafe_allow_html=True)` (cartões ao vivo e estilos) passam pelo helper `_html()`, que remove a indentação inicial de cada linha, evitando que o Markdown renderize o HTML como bloco de código `<pre><code>`.
- `status_pregao()` agora respeita fim de semana e feriados da B3 (via `_eh_feriado_b3`), ficando consistente com `classificar_sessao_ativo` (não exibe "Pregão Aberto" aos sábados/finais de semana).

### 2026-12-12 (manutenção do repositório)
- Remove arquivos ignorados do rastreamento do git (`HISTORICO_CONSTRUCAO.md`, `Prompt Pablo Spyer.txt`, `Prompt.txt`) e versiona `.gitignore` com as regras correspondentes.

### 2026-12-11
- Barra de cotações ao vivo (`render_barra_ao_vivo`): cartões ao vivo (IBOV/WIN, USDBRL/WDO e BTC-USD), cotações via `yfinance` com fallback Yahoo Chart e AwesomeAPI, `_fmt_valor` contra `NoneType`, auto-atualização `@st.fragment` e status do pregão em horário de Brasília.
- Fuso horário: todas as `datetime.now()` usam `ZoneInfo("America/Sao_Paulo")`; panos JSON gravam `data_hora_brasilia`, `dia_semana` e `timestamp_iso` (offset `-03:00`).
- Estilo âncora de mercado e narração em áudio (edge-tts) na página Análise da Inteligência.
- Segurança: gate de senha, proteção XSS (`html.escape`) e SSRF (`_url_seguro`), segredos via `st.secrets` na nuvem.

## Estrutura de Pastas e Arquivos

```
007_Projeto_B3_MorningCall/
├── Home.py                        # Ponto de entrada unico: tela de senha (sem menu lateral), logout e navegacao entre as duas paginas de conteudo
├── README.md                      # Este arquivo
├── HISTORICO_CONSTRUCAO.md        # Registro das alteracoes feitas no projeto
├── iniciar.py                     # Orquestrador e menu interativo do terminal
├── iniciar.bat                    # Inicializa o terminal (cmd /K + pause)
├── morning_call_ai.py             # Coleta de cotações, agenda (via ag_cal_eco) e parecer IA; salva panorama JSON
├── ag_cal_eco.py                  # Agente de calendario economico (multiplas fontes, dedup, traducao com memoria, validacao SSRF/XSS)
├── app_web.py                     # Dashboard Streamlit (Visao Geral, Ranking, Agente Rastreador Economico, Analise da Inteligencia, Historico)
├── config.json                    # Configuracoes (provedor_ia, modelo_ollama, gemini_api_key, modelo_gemini, prompt_analista_custom)
├── fontes_noticias.json           # Fontes RSS customizadas pelo usuario (gerado automaticamente)
├── dicionario_traducoes.json      # Memoria persistente de traducao (gerado automaticamente)
├── requirements.txt               # Dependencias Python
├── .streamlit/
│   └── config.toml                # Tema dark do Streamlit
├── historico_json/                # Panos salvos (panorama_YYYY-MM-DD_HH-MM-SS.json, em horario de Sao Paulo)
└── docs/
    └── prints/                    # Capturas de tela do dashboard (01 a 04)
```

**Papel de cada arquivo principal:**
- `iniciar.py`: orquestrador; menu que mantém o terminal visível; integra cotações, agenda e IA.
- `morning_call_ai.py`: coleta cotações globais (yfinance), delega a agenda a `ag_cal_eco`, gera o parecer via Gemini ou Ollama e grava o pano JSON.
- `ag_cal_eco.py`: agente dedicado à agenda econômica; fontes Forex Factory, TradingView e RSS Brasil; deduplicação, tradução com memória e validações de segurança (SSRF/XSS).
- `app_web.py`: painel web Streamlit em tema dark; consome os panos salvos sem alterar `iniciar.py` nem `morning_call_ai.py`.
- `config.json`: chaves, modelos e o prompt custom do analista (a chave da Gemini é lida apenas em tempo de execução, nunca gravada no código nem impressa nos logs).
- `fontes_noticias.json`: lista de feeds RSS adicionados pelo usuário na página do Agente Rastreador Econômico.
- `dicionario_traducoes.json`: memória de traduções enriquecida automaticamente pelo agente.

---

## Como Instalar e Usar

### 1. Preparar o ambiente virtual

No Windows (PowerShell), na pasta do projeto:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

As principais dependências: `streamlit`, `plotly`, `yfinance`, `requests`, `feedparser`, `google-genai`, `rich`, `beautifulsoup4`.

### 2. Configurar a inteligência artificial

Edite `config.json` definindo o provedor e a chave/modelo:

- **Gemini (nuvem):** `"provedor_ia": "gemini"`, `"gemini_api_key": "<SUA_CHAVE>"`, `"modelo_gemini": "gemini-3.5-flash"`.
- **Ollama (local):** `"provedor_ia": "ollama"`, `"modelo_ollama": "<seu_modelo>"`.

> A chave da Gemini é lida de `config.json` apenas em tempo de execução e nunca gravada no código nem impressa nos logs.

### 3. Executar

**Menu interativo no terminal** (recomendado para o fluxo completo com MT5):
```powershell
.\iniciar.bat
# ou
python iniciar.py
```
O `iniciar.bat` abre o terminal com `cmd /K + pause`. No menu, escolha a opção de Morning Call para gerar o pano do dia.

**Painel web** (Streamlit):
```powershell
streamlit run app_web.py
```
Acesse `http://localhost:8501`. No sidebar você navega pelas páginas (Visão Geral, Ranking, Agente Rastreador Econômico, Análise da Inteligência, Histórico) e pode regenerar os dados com o botão "Atualizar dados agora (rodar Morning Call)".


---

## Ponto de Entrada — `Home.py` e Gate de Senha

O `Home.py` é o ponto de entrada único do aplicativo. Ele exibe a **tela de senha sem menu lateral**: o usuário deve digitar a senha de acesso (configurada via `SENHA_ACESSO` em `st.secrets`, variável de ambiente ou `config.json`) antes de qualquer coisa carregar. Somente após a autenticação é mostrada a escolha entre as duas páginas de conteúdo:

- **Morning Call B3 — Dashboard** (`pages/1_Dashboard_Morning_Call.py`)
- **WIN & WDO — Executivo** (`pages/2_WIN_WDO_Executivo.py`)

No sidebar (somente após o login) há um botão **"Sair / Voltar à escolha de página"** que desloga o usuário e retorna à tela de senha.

O gate é **fail-closed**: se nenhuma senha estiver configurada, o acesso é negado imediatamente (`st.stop()`), impedindo qualquer navegação sem autenticação.

---

## Deploy Seguro no Streamlit Cloud

Para publicar no Streamlit Cloud de forma segura:

1. Adicione o repositório ao Streamlit Cloud e defina a branch `main`.
2. No painel do app, em **Settings → Secrets**, insira a chave da Gemini no formato `gemini_api_key = "<SUA_CHAVE>"`. Não coloque a chave no código nem no `config.json` do repositório público.
3. Defina `senha_acesso = "<SUA_SENHA>"` em **Settings → Secrets** (ou a variável de ambiente `SENHA_ACESSO`). Sem isso o `Home.py` nega o acesso (fail-closed).
4. O `config.json` versionado deve manter `"provedor_ia": "gemini"` e `"modelo_gemini": "gemini-3.5-flash"`, mas a chave real vem dos Secrets.
5. Verifique se `requirements.txt` lista todas as dependências (incluindo `feedparser`, `google-genai`, `yfinance`, `requests`, `plotly`, `streamlit`).
6. Os panos são gerados em tempo real pelo botão "Atualizar dados agora"; não é necessário versionar `historico_json/`.

> **Nota:** as capturas em `docs/prints/` refletem o estado do dashboard em `http://localhost:8501` com o pano mais recente gerado pelo Morning Call.

---

## Contribuidores

- **Leandro Dilelle** ([@Ganho-Real](https://github.com/Ganho-Real)) — criador e mantenedor do projeto.
- **Claude** — coautor no desenvolvimento inicial do dashboard.
- **Pelego** 😎 — agente pessoal do Leandro; revisão de código, correção da página WIN & WDO Executivo, fechamento de segurança (gate de senha e proteção de segredos) e placar determinístico de viés WIN/WDO.
