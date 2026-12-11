"""Leitura das preferências do painel de Energia (nada fixo no código).

Converte a configuração do painel em colunas (solar, grid_in, ...) com os
statistic_ids de cada uma, e calcula o consumo da casa como o painel faz:
home = solar + grid_in + batt_out - grid_out - batt_in.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

SOLAR = "solar"
REDE_ENTRADA = "grid_in"
REDE_SAIDA = "grid_out"
BATERIA_ENTRADA = "batt_in"
BATERIA_SAIDA = "batt_out"
CASA = "home"
GAS = "gas"
AGUA = "water"

COLUNAS_FIXAS = (SOLAR, REDE_ENTRADA, REDE_SAIDA, BATERIA_ENTRADA, BATERIA_SAIDA)


@dataclass(slots=True)
class MapaEnergia:
    """Colunas → statistic_ids, mais os aparelhos individuais."""

    colunas: dict[str, list[str]] = field(default_factory=dict)
    aparelhos: dict[str, str] = field(default_factory=dict)  # nome curto → statistic_id
    casa_medida: list[str] = field(default_factory=list)

    @property
    def statistic_ids(self) -> set[str]:
        """Todos os ids a consultar."""
        ids = {i for lista in self.colunas.values() for i in lista}
        return ids | set(self.aparelhos.values()) | set(self.casa_medida)

    @property
    def vazio(self) -> bool:
        """Painel de Energia não configurado."""
        return not self.statistic_ids

    def ordem(self) -> list[str]:
        """Ordem das colunas na resposta."""
        presentes = [c for c in (*COLUNAS_FIXAS, GAS, AGUA) if self.colunas.get(c)]
        return [*presentes, CASA, *self.aparelhos]


def _adicionar(mapa: MapaEnergia, coluna: str, statistic_id: str | None) -> None:
    if statistic_id:
        mapa.colunas.setdefault(coluna, []).append(statistic_id)


def mapear(preferencias: Mapping[str, Any] | None, nomes: Mapping[str, str] | None = None) -> MapaEnergia:
    """Monta o mapa a partir de ``EnergyManager.data``.

    ``nomes`` traduz statistic_id → nome amigável para os aparelhos.
    """
    mapa = MapaEnergia()
    if not preferencias:
        return mapa
    nomes = nomes or {}
    for fonte in preferencias.get("energy_sources", []):
        tipo = fonte.get("type")
        if tipo == "solar":
            _adicionar(mapa, SOLAR, fonte.get("stat_energy_from"))
        elif tipo == "grid":
            _adicionar(mapa, REDE_ENTRADA, fonte.get("stat_energy_from"))
            _adicionar(mapa, REDE_SAIDA, fonte.get("stat_energy_to"))
            for antigo in fonte.get("flow_from", []):  # formato legado
                _adicionar(mapa, REDE_ENTRADA, antigo.get("stat_energy_from"))
            for antigo in fonte.get("flow_to", []):
                _adicionar(mapa, REDE_SAIDA, antigo.get("stat_energy_to"))
        elif tipo == "battery":
            _adicionar(mapa, BATERIA_ENTRADA, fonte.get("stat_energy_to"))
            _adicionar(mapa, BATERIA_SAIDA, fonte.get("stat_energy_from"))
        elif tipo == "home" and fonte.get("stat_energy_to"):
            mapa.casa_medida.append(fonte["stat_energy_to"])
        elif tipo in (GAS, AGUA):
            _adicionar(mapa, tipo, fonte.get("stat_energy_from"))
    usados: set[str] = set(mapa.colunas)
    for aparelho in preferencias.get("device_consumption", []):
        sid = aparelho.get("stat_consumption")
        if not sid:
            continue
        rotulo = apelido_curto(aparelho.get("name") or nomes.get(sid) or sid, usados)
        mapa.aparelhos[rotulo] = sid
    return mapa


def apelido_curto(nome: str, usados: set[str], limite: int = 24) -> str:
    """Rótulo curto e único para usar como coluna."""
    base = nome.split(".", 1)[-1] if "." in nome and " " not in nome else nome
    base = base.strip()[:limite] or "device"
    rotulo, n = base, 2
    while rotulo in usados:
        rotulo = f"{base[: limite - 3]}_{n}"
        n += 1
    usados.add(rotulo)
    return rotulo


def consumo_casa(valores: Mapping[str, float | None]) -> float | None:
    """Consumo derivado pelo balanço; None se não há nenhuma fonte."""
    fontes = [valores.get(c) for c in COLUNAS_FIXAS]
    if all(v is None for v in fontes):
        return None
    solar, entrada, saida, b_entrada, b_saida = (v or 0.0 for v in fontes)
    return max(0.0, solar + entrada + b_saida - saida - b_entrada)
