# Histórico de Construção — B3 Morning Call (WIN/WDO)

Registra as alterações feitas na sessão de 2026-12-11 sobre o dashboard de pré-abertura da B3, para consulta futura.

## Alterações

### 1. Barra de cotações ao vivo no topo da Visão Geral
- Arquivo: `app_web.py` (função `render_barra_ao_vivo`)
- Dois cartões lado a lado: **Índice B3 — IBOV / WIN** e **Dólar Comercial — USDBRL / WDO**
- Cotações em tempo real via `yfinance` (`^BVSP`, `BRL=X`, `EWZ`, `DX-Y.NYB`) com cache de 15s
- Auto-atualização a cada 30s usando `@st.fragment(run_every=30)` (sem consumir chamadas de IA)
- Status do pregão com base no horário de Brasília (09h00–18h25 = Pregão Aberto)
- Quando o pregão está fechado, mostra a variação ao vivo do EWZ; referência do DXY sempre visível

### 2. Correção de compatibilidade com Python 3.11 (f-strings)
- Removida barra invertida dentro de expressões `{...}` das f-strings
- Variáveis de HTML extraídas para strings separadas (aspas simples) antes da inserção no f-string externo
- Validado com `python -m py_compile app_web.py` e todos os `.py` do projeto

### 3. Aumento do tamanho das fontes (legibilidade)
- Primeiro via classes CSS (`.ao-vivo-valor` 2.6rem, `.ao-vivo-delta` 1.3rem, `.ao-vivo-ref` 1.05rem, `[data-testid=...]`)
- Depois refeito com atributos `style="..."` inline nas tags HTML dos dois cartões:
  - Valor principal: `font-size: 46px; font-weight: 800; line-height: 1.15; margin: 6px 0;`
  - Variação percentual: `font-size: 24px; font-weight: 700; margin-bottom: 6px;`
  - Subtítulos (status, EWZ ao vivo, pts, DXY): `font-size: 16px;`

## Commits
- `78c75db style: aumenta tamanho das fontes dos valores e KPIs`
- `6c840c4 style: aplica font-size inline nos cartoes ao vivo do topo`

## Pendências
- `git push --force origin main` (a ser executado pelo responsável)
