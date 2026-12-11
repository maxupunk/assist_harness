"""Fontes de dados do Home Assistant (adaptadores das interfaces de ``servicos``).

Todas as consultas ao banco rodam no executor do recorder, como o próprio HA
faz, e respeitam a exposição de entidades ao assistente.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from homeassistant.components.energy.data import async_get_manager
from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.components.logbook.helpers import async_determine_event_types
from homeassistant.components.logbook.processor import EventProcessor
from homeassistant.components.recorder import get_instance, history, statistics
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .nucleo.agregacao import Ponto
from .nucleo.busca import Candidato
from .nucleo.linha_tempo import Mudanca
from .nucleo.periodo import Intervalo
from .servicos import Evento, Metadado


class FonteEntidadesHA:
    """Entidades expostas a um assistente (montadas uma vez por instância)."""

    def __init__(self, hass: HomeAssistant, assistente: str) -> None:
        """Guarda o contexto; a lista é montada sob demanda."""
        self._hass = hass
        self._assistente = assistente
        self._lista: list[Candidato] | None = None

    def candidatos(self) -> Sequence[Candidato]:
        """Entidades expostas com nome, apelidos e área."""
        if self._lista is None:
            self._lista = self._montar()
        return self._lista

    def _montar(self) -> list[Candidato]:
        hass = self._hass
        entidades = er.async_get(hass)
        dispositivos = dr.async_get(hass)
        areas = ar.async_get(hass)
        lista: list[Candidato] = []
        for estado in hass.states.async_all():
            if not async_should_expose(hass, self._assistente, estado.entity_id):
                continue
            registro = entidades.async_get(estado.entity_id)
            area_id = registro.area_id if registro else None
            if registro and not area_id and registro.device_id:
                dispositivo = dispositivos.async_get(registro.device_id)
                area_id = dispositivo.area_id if dispositivo else None
            area = areas.async_get_area(area_id) if area_id else None
            lista.append(
                Candidato(
                    entity_id=estado.entity_id,
                    nome=estado.name,
                    area=area.name if area else None,
                    apelidos=tuple(a for a in (registro.aliases if registro else ()) if isinstance(a, str)),
                    estado=estado.state,
                    unidade=estado.attributes.get(ATTR_UNIT_OF_MEASUREMENT),
                )
            )
        return lista


class FonteEstatisticasHA:
    """Estatísticas de longo prazo do recorder."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Guarda o hass."""
        self._hass = hass

    async def metadados(self, ids: set[str]) -> dict[str, Metadado]:
        """Metadados (unidade, soma/média) por statistic_id."""
        brutos = await get_instance(self._hass).async_add_executor_job(
            lambda: statistics.get_metadata(self._hass, statistic_ids=ids)
        )
        resultado = {}
        for sid, (_, meta) in brutos.items():
            tipo_media = meta.get("mean_type", StatisticMeanType.NONE)
            resultado[sid] = Metadado(
                unidade=meta.get("unit_of_measurement"),
                tem_soma=bool(meta.get("has_sum")),
                tem_media=tipo_media != StatisticMeanType.NONE or bool(meta.get("has_mean")),
                nome=meta.get("name"),
            )
        return resultado

    async def series(
        self, ids: set[str], intervalo: Intervalo, periodo: str, unidades: Mapping[str, str] | None
    ) -> dict[str, list[Ponto]]:
        """Pontos por statistic_id no período-base pedido."""
        if not ids:
            return {}
        brutos = await get_instance(self._hass).async_add_executor_job(
            statistics.statistics_during_period,
            self._hass,
            dt_util.as_utc(intervalo.inicio),
            dt_util.as_utc(intervalo.fim),
            set(ids),
            periodo,
            dict(unidades) if unidades else None,
            {"change", "mean", "min", "max"},
        )
        return {sid: [_ponto(linha) for linha in linhas] for sid, linhas in brutos.items()}


def _ponto(linha: Mapping[str, Any]) -> Ponto:
    inicio = linha["start"]
    momento = dt_util.utc_from_timestamp(inicio) if isinstance(inicio, (int, float)) else inicio
    return Ponto(
        inicio=dt_util.as_local(momento),
        variacao=linha.get("change"),
        media=linha.get("mean"),
        minimo=linha.get("min"),
        maximo=linha.get("max"),
    )


class FonteHistoricoHA:
    """Histórico de estados do recorder."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Guarda o hass."""
        self._hass = hass

    async def mudancas(self, entity_id: str, intervalo: Intervalo) -> list[Mudanca]:
        """Mudanças no intervalo, incluindo o estado vigente no início."""
        brutos = await get_instance(self._hass).async_add_executor_job(
            lambda: history.get_significant_states(
                self._hass,
                dt_util.as_utc(intervalo.inicio),
                dt_util.as_utc(intervalo.fim),
                [entity_id],
                include_start_time_state=True,
                significant_changes_only=False,
                no_attributes=True,
            )
        )
        return [
            Mudanca(dt_util.as_local(s.last_changed), s.state)
            for s in brutos.get(entity_id, [])
            if isinstance(s, State)
        ]


class FonteDiarioHA:
    """Diário (logbook) restrito às entidades informadas."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Guarda o hass."""
        self._hass = hass

    async def eventos(self, intervalo: Intervalo, entity_ids: list[str]) -> list[Evento]:
        """Eventos em ordem cronológica."""
        if not entity_ids:
            return []
        processador = EventProcessor(
            self._hass,
            async_determine_event_types(self._hass, entity_ids, None),
            entity_ids,
            timestamp=True,
        )
        brutos = await get_instance(self._hass).async_add_executor_job(
            processador.get_events, dt_util.as_utc(intervalo.inicio), dt_util.as_utc(intervalo.fim)
        )
        return [
            Evento(
                quando=dt_util.as_local(dt_util.utc_from_timestamp(float(e["when"]))),
                entity_id=e.get("entity_id"),
                nome=str(e.get("name") or e.get("entity_id") or ""),
                mensagem=str(e.get("message") or e.get("state") or ""),
            )
            for e in brutos
        ]


class FonteEnergiaHA:
    """Preferências do painel de Energia."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Guarda o hass."""
        self._hass = hass

    async def preferencias(self) -> Mapping[str, Any] | None:
        """``EnergyManager.data``."""
        gerente = await async_get_manager(self._hass)
        return gerente.data
