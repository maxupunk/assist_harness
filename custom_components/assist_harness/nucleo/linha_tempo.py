"""Resumo da linha do tempo de estados de uma entidade."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from .periodo import Intervalo

INDISPONIVEIS = frozenset({"unavailable", "unknown"})


@dataclass(frozen=True, slots=True)
class Mudanca:
    """Estado a partir de um momento."""

    quando: datetime
    estado: str


def _numero(texto: str) -> float | None:
    try:
        return float(texto)
    except TypeError, ValueError:
        return None


@dataclass(slots=True)
class ResumoLinha:
    """Tempo por estado (discreto) ou estatística simples (numérico)."""

    numerico: bool
    duracoes: dict[str, float]  # estado → horas
    mudancas: int
    ultimas: list[Mudanca]
    minimo: float | None = None
    maximo: float | None = None
    media: float | None = None
    atual: str | None = None


def resumir(mudancas: Sequence[Mudanca], intervalo: Intervalo, max_ultimas: int) -> ResumoLinha:
    """Calcula durações dentro do intervalo e as últimas mudanças."""
    ordenadas = sorted(mudancas, key=lambda m: m.quando)
    duracoes: dict[str, float] = {}
    ponderado = 0.0
    horas_numericas = 0.0
    valores: list[float] = []
    for i, m in enumerate(ordenadas):
        inicio = max(m.quando, intervalo.inicio)
        fim = min(ordenadas[i + 1].quando if i + 1 < len(ordenadas) else intervalo.fim, intervalo.fim)
        horas = max(0.0, (fim - inicio).total_seconds() / 3600)
        duracoes[m.estado] = duracoes.get(m.estado, 0.0) + horas
        if (n := _numero(m.estado)) is not None:
            valores.append(n)
            ponderado += n * horas
            horas_numericas += horas
    validos = [m for m in ordenadas if m.estado not in INDISPONIVEIS]
    numerico = bool(validos) and all(_numero(m.estado) is not None for m in validos)
    dentro = [m for m in ordenadas if m.quando >= intervalo.inicio]
    resumo = ResumoLinha(
        numerico=numerico,
        duracoes={} if numerico else duracoes,
        mudancas=max(0, len(dentro)),
        ultimas=dentro[-max_ultimas:] if not numerico else [],
        atual=ordenadas[-1].estado if ordenadas else None,
    )
    if numerico and valores:
        resumo.minimo = min(valores)
        resumo.maximo = max(valores)
        resumo.media = ponderado / horas_numericas if horas_numericas else sum(valores) / len(valores)
    return resumo
