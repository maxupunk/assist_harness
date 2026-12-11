"""Ponta a ponta com recorder de verdade: estatísticas, energia, histórico e diário."""

from __future__ import annotations

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.energy.data import async_get_manager
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import async_import_statistics
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import llm
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.recorder.common import async_wait_recording_done

from custom_components.assist_harness.const import DOMAIN


async def preparar(hass: HomeAssistant, *componentes: str) -> None:
    for componente in ("homeassistant", "llm", *componentes):
        assert await async_setup_component(hass, componente, {})
    entrada = MockConfigEntry(domain=DOMAIN, data={}, options={"cache_seconds": 0})
    entrada.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entrada.entry_id)
    await hass.async_block_till_done()


async def chamar(hass: HomeAssistant, nome: str, **args) -> llm.ToolResult:
    contexto = llm.LLMContext(platform="t", context=Context(), language="pt", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, "assist", contexto)
    return await api.async_call_tool(llm.ToolInput(tool_name=f"{DOMAIN}__{nome}", tool_args=args))


def importar(hass: HomeAssistant, entity_id: str, unidade: str, classe: str, linhas: list[dict], soma: bool) -> None:
    async_import_statistics(
        hass,
        {
            "mean_type": StatisticMeanType.NONE if soma else StatisticMeanType.ARITHMETIC,
            "has_sum": soma,
            "name": None,
            "source": "recorder",
            "statistic_id": entity_id,
            "unit_class": classe,
            "unit_of_measurement": unidade,
        },
        linhas,
    )


def inicio_ontem():
    return dt_util.start_of_local_day() - timedelta(days=1)


async def test_estatisticas_reais_de_media(recorder_mock, hass: HomeAssistant) -> None:
    await preparar(hass)
    hass.states.async_set(
        "sensor.lab_temp", "24", {"friendly_name": "Temperatura Laboratório", "unit_of_measurement": "°C"}
    )
    async_expose_entity(hass, "conversation", "sensor.lab_temp", True)
    base = inicio_ontem()
    importar(
        hass,
        "sensor.lab_temp",
        "°C",
        "temperature",
        [{"start": base + timedelta(hours=h), "mean": 20 + h % 4, "min": 19, "max": 25} for h in range(24)],
        soma=False,
    )
    await async_wait_recording_done(hass)
    resultado = await chamar(hass, "stats", entities=["temperatura laboratório"], start="yesterday", group="total")
    assert not resultado.error, resultado.data
    assert resultado.data["c"] == ["d", "lab_temp.avg", "lab_temp.min", "lab_temp.max"]
    assert resultado.data["r"] == [["total", 21.5, 19, 25]]


async def test_energia_real_do_painel(recorder_mock, hass: HomeAssistant) -> None:
    await preparar(hass, "energy")
    base = inicio_ontem()
    soma = 0.0
    linhas = []
    for h in range(24):
        soma += 1.0 if 8 <= h < 16 else 0.0
        linhas.append({"start": base + timedelta(hours=h), "state": soma, "sum": soma})
    importar(hass, "sensor.solar_kwh", "kWh", "energy", linhas, soma=True)
    importar(
        hass,
        "sensor.ac_kwh",
        "kWh",
        "energy",
        [{**linha, "sum": linha["sum"] / 2, "state": linha["state"] / 2} for linha in linhas],
        soma=True,
    )
    gerente = await async_get_manager(hass)
    await gerente.async_update(
        {
            "energy_sources": [{"type": "solar", "stat_energy_from": "sensor.solar_kwh"}],
            "device_consumption": [{"stat_consumption": "sensor.ac_kwh", "name": "AC"}],
        }
    )
    await async_wait_recording_done(hass)
    resultado = await chamar(hass, "energy", start="yesterday")
    assert not resultado.error, resultado.data
    dados = resultado.data
    assert dados["u"] == "kWh" and dados["g"] == "hour"
    total_solar = sum(linha[dados["c"].index("solar")] or 0 for linha in dados["r"])
    total_ac = sum(linha[dados["c"].index("AC")] or 0 for linha in dados["r"])
    assert round(total_solar, 1) in (7.0, 8.0) and round(total_ac, 1) in (3.5, 4.0)
    por_dia = await chamar(hass, "energy", start="yesterday", group="total")
    assert por_dia.data["c"][:2] == ["d", "solar"]


async def test_historico_real(recorder_mock, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await preparar(hass)
    freezer.move_to(dt_util.start_of_local_day() + timedelta(hours=8))
    hass.states.async_set("light.lab", "off", {"friendly_name": "Luz Laboratório"})
    async_expose_entity(hass, "conversation", "light.lab", True)
    await async_wait_recording_done(hass)
    freezer.tick(timedelta(hours=1))
    hass.states.async_set("light.lab", "on", {"friendly_name": "Luz Laboratório"})
    await async_wait_recording_done(hass)
    freezer.tick(timedelta(hours=2))
    hass.states.async_set("light.lab", "off", {"friendly_name": "Luz Laboratório"})
    await async_wait_recording_done(hass)
    freezer.tick(timedelta(hours=1))
    resultado = await chamar(hass, "history", entity="luz laboratório", start="today")
    assert not resultado.error, resultado.data
    assert resultado.data["hours"]["on"] == 2.0
    assert [m[1] for m in resultado.data["last"]][-2:] == ["on", "off"]


async def test_diario_real(recorder_mock, hass: HomeAssistant) -> None:
    await preparar(hass, "logbook")
    hass.states.async_set("light.lab", "off", {"friendly_name": "Luz Laboratório"})
    hass.states.async_set("light.oculta", "off", {"friendly_name": "Oculta"})
    async_expose_entity(hass, "conversation", "light.lab", True)
    async_expose_entity(hass, "conversation", "light.oculta", False)
    await hass.async_block_till_done()
    hass.states.async_set("light.lab", "on", {"friendly_name": "Luz Laboratório"})
    hass.states.async_set("light.oculta", "on", {"friendly_name": "Oculta"})
    await async_wait_recording_done(hass)
    resultado = await chamar(hass, "logbook", start="today")
    assert not resultado.error, resultado.data
    nomes = {linha[1] for linha in resultado.data["r"]}
    assert "Luz Laboratório" in nomes and "Oculta" not in nomes
