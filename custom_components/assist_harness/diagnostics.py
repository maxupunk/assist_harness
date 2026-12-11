"""Diagnóstico: opções efetivas, métricas e o tamanho do que vai ao modelo."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

import probatio
from homeassistant.core import HomeAssistant

from . import HarnessConfigEntry
from .ferramentas import schema
from .llm import prompt_para
from .nucleo.tabela import tamanho_tokens


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: HarnessConfigEntry) -> dict[str, Any]:
    """Opções, métricas e custo fixo estimado (prompt + schemas) por turno."""
    harness = entry.runtime_data
    opcoes = harness.opcoes
    custo_schemas = sum(
        tamanho_tokens(e.descricao) + tamanho_tokens(probatio.to_openapi(schema(e)))
        for e in opcoes.especificacoes(frozenset(hass.config.components))
    )
    return {
        "options": {k: (list(v) if isinstance(v, tuple) else v) for k, v in asdict(opcoes).items()},
        "metrics": harness.metricas.como_dict(),
        "fixed_cost_tokens_estimate": {"prompt": tamanho_tokens(prompt_para(opcoes)), "direct_schemas": custo_schemas},
    }
