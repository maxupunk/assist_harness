"""Interpretação de períodos em linguagem curta ("ontem", "-7d", "2026-12-01").

Aceitar expressões relativas economiza tokens: o modelo não precisa chamar uma
ferramenta de data nem calcular intervalos, e erra menos.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

FORMATO_AJUDA = "YYYY-MM-DD|today|yesterday|-7d|-12h|week|last_week|month|last_month|year"

_RELATIVO = re.compile(r"^-?(\d+)\s*([hdwmy])$")
_DATA_BR = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")

_SINONIMOS = {
    "hoje": "today",
    "ontem": "yesterday",
    "semana": "week",
    "esta_semana": "week",
    "semana_passada": "last_week",
    "mes": "month",
    "mês": "month",
    "este_mes": "month",
    "mes_passado": "last_month",
    "mês_passado": "last_month",
    "ano": "year",
    "este_ano": "year",
    "agora": "now",
}


_PALAVRAS_FAIXA = frozenset({"today", "yesterday", "week", "last_week", "month", "last_month", "year"})


class PeriodoInvalido(ValueError):
    """Expressão de data que não foi possível interpretar."""


@dataclass(frozen=True, slots=True)
class Intervalo:
    """Intervalo [inicio, fim) com fuso."""

    inicio: datetime
    fim: datetime

    @property
    def dias(self) -> float:
        """Duração em dias."""
        return (self.fim - self.inicio).total_seconds() / 86400


def _meia_noite(dia: date, ref: datetime) -> datetime:
    return datetime.combine(dia, time.min, tzinfo=ref.tzinfo)


def _inicio_mes(dia: date) -> date:
    return dia.replace(day=1)


def _somar_meses(dia: date, meses: int) -> date:
    total = dia.year * 12 + (dia.month - 1) + meses
    return date(total // 12, total % 12 + 1, 1)


def _normalizar(texto: str) -> str:
    chave = texto.strip().lower().replace(" ", "_")
    return _SINONIMOS.get(chave, chave)


def _como_faixa(texto: str, agora: datetime) -> Intervalo | None:
    """Interpreta a expressão como uma faixa [inicio, fim)."""
    hoje = agora.date()
    chave = _normalizar(texto)
    if chave == "now":
        return Intervalo(agora, agora)
    if chave == "today":
        return Intervalo(_meia_noite(hoje, agora), _meia_noite(hoje + timedelta(days=1), agora))
    if chave == "yesterday":
        ontem = hoje - timedelta(days=1)
        return Intervalo(_meia_noite(ontem, agora), _meia_noite(hoje, agora))
    if chave in ("week", "last_week"):
        segunda = hoje - timedelta(days=hoje.weekday())
        if chave == "last_week":
            segunda -= timedelta(days=7)
        return Intervalo(_meia_noite(segunda, agora), _meia_noite(segunda + timedelta(days=7), agora))
    if chave in ("month", "last_month"):
        inicio = _inicio_mes(hoje) if chave == "month" else _somar_meses(hoje, -1)
        return Intervalo(_meia_noite(inicio, agora), _meia_noite(_somar_meses(inicio, 1), agora))
    if chave == "year":
        inicio = date(hoje.year, 1, 1)
        return Intervalo(_meia_noite(inicio, agora), _meia_noite(date(hoje.year + 1, 1, 1), agora))
    if m := _RELATIVO.match(chave):
        n, unidade = int(m.group(1)), m.group(2)
        if unidade == "h":
            return Intervalo(agora - timedelta(hours=n), agora)
        if unidade == "d":
            return Intervalo(_meia_noite(hoje - timedelta(days=n), agora), agora)
        if unidade == "w":
            return Intervalo(_meia_noite(hoje - timedelta(weeks=n), agora), agora)
        if unidade == "m":
            return Intervalo(_meia_noite(_somar_meses(hoje, -n), agora), agora)
        return Intervalo(_meia_noite(date(hoje.year - n, 1, 1), agora), agora)
    if m := _DATA_BR.match(chave):
        dia = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        return Intervalo(_meia_noite(dia, agora), _meia_noite(dia + timedelta(days=1), agora))
    try:
        if len(chave) == 10:
            dia = date.fromisoformat(chave)
            return Intervalo(_meia_noite(dia, agora), _meia_noite(dia + timedelta(days=1), agora))
        if len(chave) == 7:  # YYYY-MM
            dia = date.fromisoformat(f"{chave}-01")
            return Intervalo(_meia_noite(dia, agora), _meia_noite(_somar_meses(dia, 1), agora))
        momento = datetime.fromisoformat(texto.strip())
    except ValueError:
        return None
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=agora.tzinfo)
    return Intervalo(momento, momento)


def resolver_intervalo(inicio: str | None, fim: str | None, agora: datetime) -> Intervalo:
    """Resolve o par (inicio, fim) informado pela IA num intervalo concreto.

    - Só ``inicio``: palavras-chave de faixa ("yesterday", "last_month", "week")
      valem inteiras; datas ("2026-12-01") e deslocamentos ("-7d") vão até
      agora — é o que os modelos querem dizer quando omitem o fim. Para um dia
      único, informe o mesmo dia em ``fim``.
    - ``fim`` é inclusivo para datas ("2026-12-03" inclui o dia 3).
    - O fim nunca passa de ``agora``.
    """
    faixa_ini = _como_faixa(inicio or "today", agora)
    if faixa_ini is None:
        raise PeriodoInvalido(f"start '{inicio}' invalid; use {FORMATO_AJUDA}")
    if fim:
        faixa_fim = _como_faixa(fim, agora)
        if faixa_fim is None:
            raise PeriodoInvalido(f"end '{fim}' invalid; use {FORMATO_AJUDA}")
        termino = faixa_fim.fim
    else:
        termino = faixa_ini.fim if _normalizar(inicio or "today") in _PALAVRAS_FAIXA else agora
    termino = min(termino, agora)
    if termino <= faixa_ini.inicio:
        raise PeriodoInvalido("end must be after start")
    return Intervalo(faixa_ini.inicio, termino)
