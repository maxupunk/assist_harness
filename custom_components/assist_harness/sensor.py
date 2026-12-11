"""Sensores de uso: acompanhar o custo do harness sem abrir o diagnóstico."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import SensorEntity, SensorEntityDescription, SensorStateClass
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HarnessConfigEntry
from .const import DOMAIN, NOME
from .metricas import Metricas


@dataclass(frozen=True, kw_only=True)
class DescricaoMetrica(SensorEntityDescription):
    """Descrição + como ler o valor das métricas."""

    valor: Callable[[Metricas], int]


DESCRICOES = (
    DescricaoMetrica(key="tool_calls", translation_key="tool_calls", valor=lambda m: m.total_chamadas),
    DescricaoMetrica(key="tokens_delivered", translation_key="tokens_delivered", valor=lambda m: m.tokens_entregues),
    DescricaoMetrica(key="decision_calls", translation_key="decision_calls", valor=lambda m: m.chamadas_ia),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: HarnessConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Cria os sensores de métricas."""
    async_add_entities(SensorMetrica(entry, d) for d in DESCRICOES)


class SensorMetrica(SensorEntity):
    """Contador acumulado desde a última inicialização."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    entity_description: DescricaoMetrica

    def __init__(self, entry: HarnessConfigEntry, descricao: DescricaoMetrica) -> None:
        """Liga o sensor às métricas da entrada."""
        self.entity_description = descricao
        self._metricas = entry.runtime_data.metricas
        self._attr_unique_id = f"{entry.entry_id}_{descricao.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name=NOME, entry_type=DeviceEntryType.SERVICE
        )

    @property
    def native_value(self) -> int:
        """Valor atual do contador."""
        return self.entity_description.valor(self._metricas)

    async def async_added_to_hass(self) -> None:
        """Atualiza quando as métricas mudam."""
        self.async_on_remove(self._metricas.ouvir(self._ao_mudar))

    @callback
    def _ao_mudar(self) -> None:
        self.async_write_ha_state()
