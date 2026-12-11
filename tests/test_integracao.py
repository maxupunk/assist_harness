"""Integração com um Home Assistant real (fluxo, plataforma llm, exposição, IA)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import llm
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import MockConfigEntry

from custom_components.assist_harness.config_flow import SECAO_AVANCADO, SECAO_IA
from custom_components.assist_harness.const import (
    CONF_DESAMBIGUAR,
    CONF_FERRAMENTAS,
    CONF_IA,
    CONF_MODO,
    CONF_RESUMIR,
    DOMAIN,
)
from custom_components.assist_harness.diagnostics import async_get_config_entry_diagnostics

ASSISTENTE = "conversation"
IA = "ai_task.barata"


def contexto() -> llm.LLMContext:
    return llm.LLMContext(platform="test", context=Context(), language="pt-BR", assistant=ASSISTENTE, device_id=None)


@pytest.fixture
async def base(recorder_mock, hass: HomeAssistant) -> HomeAssistant:
    """HA com recorder, llm e duas entidades, só uma exposta."""
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "llm", {})
    hass.states.async_set(
        "sensor.lab_temp", "24.5", {"friendly_name": "Temperatura Laboratório", "unit_of_measurement": "°C"}
    )
    hass.states.async_set("sensor.segredo", "1", {"friendly_name": "Temperatura Cofre"})
    async_expose_entity(hass, ASSISTENTE, "sensor.lab_temp", True)
    async_expose_entity(hass, ASSISTENTE, "sensor.segredo", False)
    return hass


async def configurar(hass: HomeAssistant, **opcoes) -> MockConfigEntry:
    entrada = MockConfigEntry(domain=DOMAIN, title="Assist Harness", data={}, options=opcoes)
    entrada.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entrada.entry_id)
    await hass.async_block_till_done()
    return entrada


async def ferramentas(hass: HomeAssistant) -> dict[str, llm.Tool]:
    api = await llm.async_get_api(hass, "assist", contexto())
    return {t.name: t for t in api.tools}, api


async def chamar(hass: HomeAssistant, nome: str, **args) -> llm.ToolResult:
    api = await llm.async_get_api(hass, "assist", contexto())
    return await api.async_call_tool(llm.ToolInput(tool_name=f"{DOMAIN}__{nome}", tool_args=args))


# --- fluxo de configuração -------------------------------------------------


async def test_fluxo_cria_com_padroes(recorder_mock, hass: HomeAssistant) -> None:
    resultado = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert resultado["type"] is FlowResultType.FORM
    resultado = await hass.config_entries.flow.async_configure(
        resultado["flow_id"],
        {
            CONF_FERRAMENTAS: ["energy", "stats"],
            SECAO_IA: {CONF_MODO: "direct", CONF_RESUMIR: False, CONF_DESAMBIGUAR: False},
            SECAO_AVANCADO: {"max_rows": 20, "decimals": 2, "cache_seconds": 0, "summarize_over_tokens": 300},
        },
    )
    assert resultado["type"] is FlowResultType.CREATE_ENTRY
    assert resultado["options"][CONF_FERRAMENTAS] == ["energy", "stats"]
    assert resultado["options"]["max_rows"] == 20 and resultado["options"][CONF_IA] is None


async def test_fluxo_exige_ia_para_modo_roteado(recorder_mock, hass: HomeAssistant) -> None:
    resultado = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    resultado = await hass.config_entries.flow.async_configure(
        resultado["flow_id"],
        {
            CONF_FERRAMENTAS: ["energy"],
            SECAO_IA: {CONF_MODO: "routed", CONF_RESUMIR: False, CONF_DESAMBIGUAR: False},
            SECAO_AVANCADO: {"max_rows": 31, "decimals": 1, "cache_seconds": 60, "summarize_over_tokens": 400},
        },
    )
    assert resultado["type"] is FlowResultType.FORM and resultado["errors"] == {"base": "ia_obrigatoria"}


async def test_opcoes_recarregam(base: HomeAssistant) -> None:
    entrada = await configurar(base)
    resultado = await base.config_entries.options.async_init(entrada.entry_id)
    resultado = await base.config_entries.options.async_configure(
        resultado["flow_id"],
        {
            CONF_FERRAMENTAS: ["find"],
            SECAO_IA: {CONF_IA: IA, CONF_MODO: "routed", CONF_RESUMIR: True, CONF_DESAMBIGUAR: True},
            SECAO_AVANCADO: {"max_rows": 31, "decimals": 1, "cache_seconds": 60, "summarize_over_tokens": 400},
        },
    )
    assert resultado["type"] is FlowResultType.CREATE_ENTRY
    await base.async_block_till_done()
    nomes, api = await ferramentas(base)
    assert f"{DOMAIN}__ask" in nomes and f"{DOMAIN}__find" not in nomes
    assert f"{DOMAIN}__ask" in api.api_prompt


# --- plataforma llm --------------------------------------------------------


async def test_ferramentas_entram_no_assist_e_saem_ao_descarregar(base: HomeAssistant) -> None:
    entrada = await configurar(base)
    nomes, api = await ferramentas(base)
    # energy/logbook só aparecem com as integrações carregadas (não estão neste HA)
    esperadas = {f"{DOMAIN}__{n}" for n in ("find", "stats", "history")}
    assert f"{DOMAIN}__energy" not in nomes
    assert esperadas <= set(nomes)
    assert "c=columns" in api.api_prompt
    assert all(nomes[n].annotations.read_only for n in esperadas)
    assert await base.config_entries.async_unload(entrada.entry_id)
    nomes, _ = await ferramentas(base)
    assert not any(n.startswith(DOMAIN) for n in nomes)


async def test_find_respeita_exposicao(base: HomeAssistant) -> None:
    await configurar(base)
    resultado = await chamar(base, "find", query="temperatura")
    assert not resultado.error
    ids = [linha[0] for linha in resultado.data["r"]]
    assert ids == ["sensor.lab_temp"]


async def test_erro_volta_curto_para_ia(base: HomeAssistant) -> None:
    await configurar(base)
    resultado = await chamar(base, "history", entity="sensor.segredo")
    assert resultado.error and "not found among exposed" in resultado.data["error"]


async def test_cache_e_sensores_de_metricas(base: HomeAssistant) -> None:
    await configurar(base)
    await chamar(base, "find", query="temperatura")
    await chamar(base, "find", query="temperatura")
    await base.async_block_till_done()
    estados = {s.entity_id: s.state for s in base.states.async_all("sensor") if "harness" in s.entity_id}
    assert "2" in estados.values()
    entrada = base.config_entries.async_entries(DOMAIN)[0]
    diag = await async_get_config_entry_diagnostics(base, entrada)
    assert diag["metrics"]["cache_hits"] == 1 and diag["metrics"]["calls"] == {"find": 2}
    custos = diag["fixed_cost_tokens_per_turn"]["by_mode"]
    # o modo roteado custa por turno uma fração do direto
    assert custos["routed"] * 3 < custos["direct"] < 800
    assert diag["fixed_cost_tokens_per_turn"]["current"] == custos["direct"]


# --- IA de decisão ---------------------------------------------------------


async def test_modo_roteado_planeja_executa_e_resume(base: HomeAssistant) -> None:
    await configurar(base, **{CONF_IA: IA, CONF_MODO: "routed", CONF_RESUMIR: True, "summarize_over_tokens": 1})
    pedidos = []

    async def gerar(hass, *, task_name, entity_id, instructions, structure=None, context=None, **_):
        pedidos.append(task_name)
        assert entity_id == IA
        if task_name.endswith("route"):
            return SimpleNamespace(data={"calls": [{"tool": "find", "args": '{"query": "temperatura"}'}]})
        assert "sensor.lab_temp" in instructions
        return SimpleNamespace(data="Laboratório: 24,5 °C")

    with patch("custom_components.assist_harness.decisao.ai_task.async_generate_data", side_effect=gerar):
        resultado = await chamar(base, "ask", question="qual a temperatura do laboratório?")
    assert not resultado.error
    assert resultado.data == {"summary": "Laboratório: 24,5 °C"}
    assert pedidos == [f"{DOMAIN}_route", f"{DOMAIN}_summarize"]


async def test_modo_roteado_falha_da_ia_vira_erro_curto(base: HomeAssistant) -> None:
    from homeassistant.exceptions import HomeAssistantError

    await configurar(base, **{CONF_IA: IA, CONF_MODO: "routed"})
    with patch(
        "custom_components.assist_harness.decisao.ai_task.async_generate_data",
        side_effect=HomeAssistantError("quota"),
    ):
        resultado = await chamar(base, "ask", question="quanto gerei ontem?")
    assert resultado.error and "decision AI unavailable" in resultado.data["error"]


async def test_sem_ia_forca_modo_direto(base: HomeAssistant) -> None:
    await configurar(base, **{CONF_MODO: "routed"})
    nomes, _ = await ferramentas(base)
    assert f"{DOMAIN}__ask" not in nomes and f"{DOMAIN}__stats" in nomes


async def test_desambiguacao_pela_ia(base: HomeAssistant) -> None:
    base.states.async_set("sensor.cozinha_temp", "26", {"friendly_name": "Temperatura Cozinha"})
    async_expose_entity(base, ASSISTENTE, "sensor.cozinha_temp", True)
    await configurar(base, **{CONF_IA: IA, CONF_MODO: "direct", CONF_DESAMBIGUAR: True})

    async def gerar(hass, *, task_name, instructions, structure=None, **_):
        assert task_name.endswith("disambiguate") and "sensor.cozinha_temp" in instructions
        return SimpleNamespace(data={"entity_id": "sensor.cozinha_temp"})

    with patch("custom_components.assist_harness.decisao.ai_task.async_generate_data", side_effect=gerar):
        resultado = await chamar(base, "history", entity="temperatura", start="today")
    assert not resultado.error and resultado.data["id"] == "sensor.cozinha_temp"


async def test_modo_ambos_e_resposta_pequena_sem_resumo(base: HomeAssistant) -> None:
    await configurar(base, **{CONF_IA: IA, CONF_MODO: "both", CONF_RESUMIR: True})
    nomes, api = await ferramentas(base)
    assert {f"{DOMAIN}__ask", f"{DOMAIN}__find"} <= set(nomes) and "c=columns" in api.api_prompt

    async def gerar(hass, *, task_name, **_):
        assert task_name.endswith("route")  # resultado pequeno: não chama o resumo
        return SimpleNamespace(data={"calls": [{"tool": "find", "args": '{"query":"laboratorio"}'}]})

    with patch("custom_components.assist_harness.decisao.ai_task.async_generate_data", side_effect=gerar):
        resultado = await chamar(base, "ask", question="o que tem no laboratório?")
    assert resultado.data["find"]["r"][0][0] == "sensor.lab_temp"
    assert resultado.data["find"]["args"] == {"query": "laboratorio"}
