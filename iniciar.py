import os
import sys
import subprocess
import getpass
from pathlib import Path
from google import genai

BASE_DIR = Path(__file__).resolve().parent
VENV_DIR = BASE_DIR / ".venv"
VENV_PY = VENV_DIR / "Scripts" / "python.exe"
REQUIREMENTS = BASE_DIR / "requirements.txt"


def garantir_ambiente_virtual():
    """Cria o .venv e instala o requirements.txt dentro dele, se ainda não existirem."""
    if not VENV_PY.exists():
        subprocess.run([sys.executable, "-m", "venv", str(VENV_DIR)], check=True)
    subprocess.run(
        [str(VENV_PY), "-m", "pip", "install", "-r", str(REQUIREMENTS)],
        check=True,
    )


# --- Garante execução pelo Python do .venv ANTES de importar libs externas ---
if Path(sys.executable).resolve() != VENV_PY.resolve():
    garantir_ambiente_virtual()
    os.execv(str(VENV_PY), [str(VENV_PY), str(__file__)] + sys.argv[1:])

import json

import requests
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt
from rich.table import Table

from morning_call_ai import (
    OLLAMA_BASE_URL,
    HISTORICO_DIR,
    detectar_modelo_ollama,
    executar as executar_morning_call,
)
from config_segura import mesclar_e_salvar_config

console = Console()
CONFIG_PATH = BASE_DIR / "config.json"


def carregar_config():
    if CONFIG_PATH.exists():
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def salvar_config(config):
    """Grava a configuração com merge e SEM segredos (ver config_segura.py).

    Chaves de API/senhas nunca são persistidas no config.json; para uso
    local, defina a variável de ambiente GEMINI_API_KEY.
    """
    mesclar_e_salvar_config(CONFIG_PATH, config)


def listar_modelos_ollama():
    try:
        resp = requests.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=5)
        resp.raise_for_status()
        return [m["name"] for m in resp.json().get("models", [])]
    except Exception:
        return []


def selecionar_modelo():
    modelos = listar_modelos_ollama()
    if not modelos:
        console.print(
            Panel(
                "[bold red]Nenhum modelo Ollama encontrado ou serviço indisponível em localhost:11434.[/bold red]",
                title="Ollama",
                border_style="red",
            )
        )
        return

    tabela = Table(title="Modelos Ollama instalados", box=None, expand=True)
    tabela.add_column("#", style="cyan", width=4)
    tabela.add_column("Modelo", style="white")
    for i, m in enumerate(modelos, 1):
        tabela.add_row(str(i), m)
    console.print(tabela)

    escolha = Prompt.ask("Número do modelo a usar", default="1")
    try:
        idx = int(escolha) - 1
        if 0 <= idx < len(modelos):
            cfg = carregar_config()
            cfg["modelo_ollama"] = modelos[idx]
            cfg["provedor_ia"] = "ollama"
            salvar_config(cfg)
            console.print(f"[green]Modelo salvo: {modelos[idx]}[/green]")
        else:
            console.print("[red]Opção inválida.[/red]")
    except ValueError:
        console.print("[red]Entrada inválida.[/red]")


def consultar_historico():
    if not HISTORICO_DIR.exists():
        console.print("[yellow]Pasta historico_json ainda não existe.[/yellow]")
        return

    arquivos = sorted(HISTORICO_DIR.glob("panorama_*.json"), reverse=True)
    if not arquivos:
        console.print("[yellow]Nenhum histórico encontrado.[/yellow]")
        return

    tabela = Table(title="Histórico de Morning Calls", box=None, expand=True)
    tabela.add_column("#", style="cyan", width=4)
    tabela.add_column("Data / Hora", style="white")
    tabela.add_column("Arquivo", style="dim")
    for i, a in enumerate(arquivos, 1):
        nome = a.stem.replace("panorama_", "").replace("_", " ")
        tabela.add_row(str(i), nome, a.name)
    console.print(tabela)

    escolha = Prompt.ask("Número do dia a exibir", default="1")
    try:
        idx = int(escolha) - 1
        if 0 <= idx < len(arquivos):
            dados = json.loads(arquivos[idx].read_text(encoding="utf-8"))
            parecer = dados.get("parecer_analista_ia")
            modelo = dados.get("modelo_ia_utilizado", "N/D")
            if parecer:
                console.print(
                    Panel(
                        f"[bold]Modelo:[/bold] {modelo}\n\n{parecer}",
                        title=f"Parecer - {arquivos[idx].stem}",
                        border_style="green",
                    )
                )
            else:
                console.print("[yellow]Sem parecer salvo neste arquivo.[/yellow]")
        else:
            console.print("[red]Opção inválida.[/red]")
    except ValueError:
        console.print("[red]Entrada inválida.[/red]")


def instalar_dependencias():
    if not VENV_PY.exists():
        console.print("[red]Ambiente virtual .venv não encontrado.[/red]")
        return
    console.print("[bold cyan]Instalando/atualizando dependências na .venv...[/bold cyan]")
    subprocess.run([str(VENV_PY), "-m", "pip", "install", "-r", str(REQUIREMENTS)])


def abrir_dashboard_web():
    """Lança o dashboard Streamlit (app_web.py) sem bloquear o menu interativo."""
    app = BASE_DIR / "app_web.py"
    if not VENV_PY.exists():
        console.print("[red]Ambiente virtual .venv não encontrado.[/red]")
        return
    if not app.exists():
        console.print("[red]app_web.py não encontrado.[/red]")
        return
    console.print(
        "[bold cyan]Iniciando dashboard Streamlit em http://localhost:8501 ...[/bold cyan]"
    )
    subprocess.Popen(
        [str(VENV_PY), "-m", "streamlit", "run", str(app), "--server.port=8501"]
    )
    console.print("[green]Dashboard em execução: http://localhost:8501[/green]")


def configurar_gemini():
    """Lê a chave API do config.json (ou pede se não houver), lista modelos disponíveis e deixa o usuário escolher qual usar."""
    cfg = carregar_config()
    # A chave não é mais gravada em disco: vem da variável de ambiente
    # (ou é pedida na hora, só para listar os modelos).
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("gemini_api_key")

    if not api_key:
        api_key = getpass.getpass("Chave API do Google Gemini: ")
        if not api_key:
            console.print("[red]Chave nao informada.[/red]")
            return

    try:
        client = genai.Client(api_key=api_key)
        modelos = []
        for m in client.models.list():
            nome = m.name
            if nome.startswith("models/"):
                nome = nome[len("models/"):]
            if "flash" in nome.lower() or "gemini" in nome.lower():
                modelos.append(nome)
    except Exception as e:
        console.print(f"[red]Erro ao listar modelos Gemini: {str(e)}[/red]")
        return

    if not modelos:
        console.print("[red]Nenhum modelo Gemini disponível para esta chave.[/red]")
        return

    tabela = Table(title="Modelos Gemini disponíveis", box=None, expand=True)
    tabela.add_column("#", style="cyan", width=4)
    tabela.add_column("Modelo", style="white")
    for i, m in enumerate(modelos, 1):
        tabela.add_row(str(i), m)
    console.print(tabela)

    escolha = Prompt.ask("Número do modelo a usar", default="1")
    try:
        idx = int(escolha) - 1
        if 0 <= idx < len(modelos):
            # Só modelo/provedor são persistidos; a chave nunca vai ao disco.
            cfg["modelo_gemini"] = modelos[idx]
            cfg["provedor_ia"] = "gemini"
            salvar_config(cfg)
            console.print(f"[green]Modelo salvo: {modelos[idx]}[/green]")
            console.print(
                "[yellow]A chave do Gemini nao foi gravada em disco. "
                "Defina a variavel de ambiente GEMINI_API_KEY para o "
                "Morning Call usa-la.[/yellow]"
            )
        else:
            console.print("[red]Opção inválida.[/red]")
    except ValueError:
        console.print("[red]Entrada inválida.[/red]")


def menu():
    while True:
        console.clear()
        console.print(
            Panel(
                "[bold blue]MORNING CALL B3[/bold blue]\n"
                "Ecossistema de análise pré-abertura",
                title="Menu Principal",
                border_style="blue",
            )
        )
        tabela = Table(box=None, expand=True)
        tabela.add_column("Opção", style="cyan", width=8)
        tabela.add_column("Ação", style="white")
        tabela.add_row("[1]", "Executar Morning Call Agora")
        tabela.add_row("[2]", "Selecionar Modelo do Ollama")
        tabela.add_row("[3]", "Consultar Histórico")
        tabela.add_row("[4]", "Verificar/Instalar Dependências")
        tabela.add_row("[5]", "Configurar Chave API Gemini")
        tabela.add_row("[6]", "Abrir Dashboard Web (Streamlit)")
        tabela.add_row("[0]", "Sair")
        console.print(tabela)

        escolha = Prompt.ask("Escolha uma opção", default="1")

        if escolha == "1":
            executar_morning_call()
        elif escolha == "2":
            selecionar_modelo()
        elif escolha == "3":
            consultar_historico()
        elif escolha == "4":
            instalar_dependencias()
        elif escolha == "5":
            configurar_gemini()
        elif escolha == "6":
            abrir_dashboard_web()
        elif escolha == "0":
            console.print("[bold green]Encerrando.[/bold green]")
            break
        else:
            console.print("[red]Opção inválida.[/red]")

        if escolha != "0":
            Prompt.ask("\nPressione ENTER para voltar ao menu")


if __name__ == "__main__":
    menu()
