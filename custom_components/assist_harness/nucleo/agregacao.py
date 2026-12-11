"""Agregação de séries estatísticas em hora/dia/semana/mês/total.

O recorder devolve linhas por período-base; aqui elas são reagrupadas e, se
passarem do limite de linhas, o agrupamento engrossa sozinho (dia → semana →
mês → total). Assim a IA nunca recebe centenas de linhas.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from .periodo import Intervalo


class Agrupamento(StrEnum):
    """Granularidade da resposta."""

    HORA = "hour"
    DIA = "day"
    SEMANA = "week"
    MES = "month"
    TOTAL = "total"
    AUTO = "auto"


class Tipo(StrEnum):
    """Como reduzir uma série."""

    VARIACAO = "change"  # medidores acumulados (kWh, m³): soma das variações
    MEDIA = "mean"  # medições (°C, W, %): média, mínimo e máximo


_ORDEM = [Agrupamento.HORA, Agrupamento.DIA, Agrupamento.SEMANA, Agrupamento.MES, Agrupamento.TOTAL]


@dataclass(frozen=True, slots=True)
class Ponto:
    """Uma linha do recorder já convertida (início local + valores)."""

    inicio: datetime
    variacao: float | None = None
    media: float | None = None
    minimo: float | None = None
    maximo: float | None = None


def periodo_base(intervalo: Intervalo, agrupamento: Agrupamento) -> str:
    """Período do recorder a consultar para o agrupamento pedido."""
    if agrupamento is Agrupamento.HORA or (agrupamento is Agrupamento.AUTO and intervalo.dias <= 2):
        return "hour"
    if agrupamento is Agrupamento.MES or intervalo.dias > 400:
        return "month"
    return "day"


def agrupamento_efetivo(intervalo: Intervalo, agrupamento: Agrupamento, max_linhas: int) -> Agrupamento:
    """Escolhe o agrupamento final: resolve AUTO e engrossa até caber em ``max_linhas``."""
    if agrupamento is Agrupamento.AUTO:
        if intervalo.dias <= 2:
            agrupamento = Agrupamento.HORA
        elif intervalo.dias <= 1.5 * max_linhas:
            agrupamento = Agrupamento.DIA
        else:
            agrupamento = Agrupamento.MES
    indice = _ORDEM.index(agrupamento)
    while indice < len(_ORDEM) - 1 and _estimar_linhas(intervalo, _ORDEM[indice]) > max_linhas:
        indice += 1
    return _ORDEM[indice]


def _estimar_linhas(intervalo: Intervalo, agrupamento: Agrupamento) -> float:
    horas = intervalo.dias * 24
    return {
        Agrupamento.HORA: horas,
        Agrupamento.DIA: intervalo.dias,
        Agrupamento.SEMANA: intervalo.dias / 7,
        Agrupamento.MES: intervalo.dias / 30.4,
        Agrupamento.TOTAL: 1,
    }[agrupamento]


def chave_grupo(momento: datetime, agrupamento: Agrupamento) -> str:
    """Rótulo ISO do balde ao qual o momento pertence."""
    if agrupamento is Agrupamento.HORA:
        return momento.strftime("%Y-%m-%d %H")
    if agrupamento is Agrupamento.DIA:
        return momento.strftime("%Y-%m-%d")
    if agrupamento is Agrupamento.SEMANA:
        return (momento - timedelta(days=momento.weekday())).strftime("%Y-%m-%d")
    if agrupamento is Agrupamento.MES:
        return momento.strftime("%Y-%m")
    return "total"


def agrupar_variacao(pontos: Iterable[Ponto], agrupamento: Agrupamento) -> dict[str, float]:
    """Soma as variações por balde."""
    baldes: dict[str, float] = {}
    for p in pontos:
        if p.variacao is None:
            continue
        chave = chave_grupo(p.inicio, agrupamento)
        baldes[chave] = baldes.get(chave, 0.0) + p.variacao
    return baldes


def agrupar_media(pontos: Iterable[Ponto], agrupamento: Agrupamento) -> dict[str, tuple[float, float, float]]:
    """Média (ponderada por linha), mínimo e máximo por balde."""
    acumulado: dict[str, list[float]] = {}
    for p in pontos:
        if p.media is None:
            continue
        chave = chave_grupo(p.inicio, agrupamento)
        soma, n, minimo, maximo = acumulado.get(chave, [0.0, 0, float("inf"), float("-inf")])
        acumulado[chave] = [
            soma + p.media,
            n + 1,
            min(minimo, p.minimo if p.minimo is not None else p.media),
            max(maximo, p.maximo if p.maximo is not None else p.media),
        ]
    return {k: (s / n, mn, mx) for k, (s, n, mn, mx) in acumulado.items()}


def combinar_colunas(
    series: Mapping[str, Mapping[str, float]], ordem: Sequence[str]
) -> tuple[list[str], list[list[float | None]]]:
    """Junta séries {coluna: {balde: valor}} em linhas ordenadas por balde."""
    baldes = sorted({b for serie in series.values() for b in serie})
    linhas = [[series.get(col, {}).get(b) for col in ordem] for b in baldes]
    return baldes, linhas
