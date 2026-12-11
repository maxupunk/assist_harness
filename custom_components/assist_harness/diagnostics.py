"""Diagnóstico: opções efetivas, métricas e o custo fixo por turno de cada modo."""

from __future__ import annotations

from dataclasses import asdict, replace
from typing import Any

import probatio
from homeassistant.core import HomeAssistant

from . import HarnessConfigEntry
from .const import Modo
from .ferramentas import schema
from .harness import Opcoes
from .llm import prompt_para
from .nucleo.catalogo import PERGUNTAR, Especificacao
from .nucleo.tabela import tamanho_tokens


def _custo(especificacoes: tuple[Especificacao, ...]) -> int:
    return sum(tamanho_tokens(e.descricao) + tamanho_tokens(probatio.to_openapi(schema(e))) for e in especificacoes)


def custo_por_modo(opcoes: Opcoes, especificacoes: tuple[Especificacao, ...]) -> dict[str, int]:
    """Tokens que o harness acrescenta a todo turno do modelo principal, por modo."""
    direto = _custo(especificacoes) + tamanho_tokens(prompt_para(replace(opcoes, modo=Modo.DIRETO)))
    roteado = _custo((PERGUNTAR,)) + tamanho_tokens(prompt_para(replace(opcoes, modo=Modo.ROTEADO)))
    return {
        Modo.DIRETO.value: direto,
        Modo.ROTEADO.value: roteado,
        Modo.AMBOS.value: _custo((*especificacoes, PERGUNTAR))
        + tamanho_tokens(prompt_para(replace(opcoes, modo=Modo.AMBOS))),
    }


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: HarnessConfigEntry) -> dict[str, Any]:
    """Opções, métricas e custo fixo estimado por turno."""
    harness = entry.runtime_data
    opcoes = harness.opcoes
    custos = custo_por_modo(opcoes, opcoes.especificacoes(frozenset(hass.config.components)))
    metricas = harness.metricas.como_dict()
    return {
        "options": {k: (list(v) if isinstance(v, tuple) else v) for k, v in asdict(opcoes).items()},
        "metrics": metricas,
        "fixed_cost_tokens_per_turn": {"current": custos[opcoes.modo.value], "by_mode": custos},
        "avg_decision_tokens_per_call": (
            metricas["decision_tokens_in"] // metricas["decision_calls"] if metricas["decision_calls"] else 0
        ),
    }
