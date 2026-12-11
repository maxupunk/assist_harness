"""Plataforma ``llm``: injeta as ferramentas do harness na API Assist.

Não é preciso escolher outra API no agente de conversa: com a integração
configurada, as ferramentas aparecem junto das do Assist e respeitam as
entidades expostas a ele.
"""

from __future__ import annotations

from homeassistant.components.llm import LLMTools
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.llm import LLMContext, Tool

from .const import ASSISTENTE_API, DOMAIN, Modo
from .ferramentas import FerramentaDireta, FerramentaPerguntar
from .harness import Harness, Opcoes
from .nucleo.periodo import FORMATO_AJUDA

PROMPT_DIRETO = (
    f"{DOMAIN} tools: read-only past data of exposed entities. Dates: {FORMATO_AJUDA}; end inclusive. "
    "Results are compact: c=columns r=rows t=totals u=unit g=grouping y=year. "
    "energy=kWh balance (solar/grid/battery/home/devices); stats=sensor trends; "
    "history=state durations; logbook=events; find=locate entities."
)
PROMPT_ROTEADO = (
    f"For any question about past home data (energy, sensor history or statistics, events), "
    f"call {DOMAIN}__ask with the full question including dates."
)


def prompt_para(opcoes: Opcoes) -> str:
    """Instruções curtas conforme o modo."""
    if opcoes.modo is Modo.ROTEADO:
        return PROMPT_ROTEADO
    if opcoes.modo is Modo.AMBOS:
        return f"{PROMPT_DIRETO} {PROMPT_ROTEADO}"
    return PROMPT_DIRETO


def _harness(hass: HomeAssistant) -> Harness | None:
    entradas = hass.config_entries.async_loaded_entries(DOMAIN)
    return entradas[0].runtime_data if entradas else None


@callback
def async_get_tools(hass: HomeAssistant, llm_context: LLMContext, api_id: str) -> LLMTools | None:
    """Ferramentas do harness para a API Assist."""
    if api_id != ASSISTENTE_API or (harness := _harness(hass)) is None:
        return None
    opcoes = harness.opcoes
    sessao = harness.sessao(llm_context)
    ferramentas: list[Tool] = []
    if opcoes.modo in (Modo.DIRETO, Modo.AMBOS):
        ferramentas.extend(FerramentaDireta(e, sessao) for e in sessao.especificacoes)
    if opcoes.modo in (Modo.ROTEADO, Modo.AMBOS) and sessao.especificacoes:
        ferramentas.append(FerramentaPerguntar(sessao))
    if not ferramentas:
        return None
    return LLMTools(tools=ferramentas, prompt=prompt_para(opcoes))
