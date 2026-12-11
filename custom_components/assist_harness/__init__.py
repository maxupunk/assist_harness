"""Assist Harness: ferramentas econômicas de histórico, estatística e energia para o Assist."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .harness import Harness, Opcoes

PLATAFORMAS = [Platform.SENSOR]

type HarnessConfigEntry = ConfigEntry[Harness]


async def async_setup_entry(hass: HomeAssistant, entry: HarnessConfigEntry) -> bool:
    """Monta o harness; a plataforma ``llm`` passa a oferecer as ferramentas."""
    entry.runtime_data = Harness(hass, Opcoes.de(entry.options))
    await hass.config_entries.async_forward_entry_setups(entry, PLATAFORMAS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HarnessConfigEntry) -> bool:
    """Descarrega; sem entrada carregada as ferramentas somem do Assist."""
    return await hass.config_entries.async_unload_platforms(entry, PLATAFORMAS)
