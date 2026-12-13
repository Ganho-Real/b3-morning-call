"""Painel executivo dark mode (WIN/WDO e B3) — visão isolada do Morning Call.

Reaproveita os panos salvos por morning_call_ai.py sem alterar a logica
principal do projeto (iniciar.py, morning_call_ai.py, ag_cal_eco.py).
"""

from .pagina_executiva import render_pagina_executiva

__all__ = ["render_pagina_executiva"]
