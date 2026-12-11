"""Catálogo declarativo das ferramentas: fonte única (DRY).

Cada especificação gera, sem repetição:
- o schema de parâmetros entregue ao modelo principal (camada HA);
- o catálogo compacto lido pela IA de decisão (``texto_catalogo``);
- a validação dos argumentos que a IA de decisão propõe.

Descrições em inglês curto: tokenizam melhor e todo modelo entende; as
respostas ao usuário continuam no idioma da conversa.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from .agregacao import Agrupamento
from .periodo import FORMATO_AJUDA


class TipoParametro(StrEnum):
    """Tipos aceitos nos parâmetros."""

    TEXTO = "str"
    INTEIRO = "int"
    LISTA = "list"
    OPCAO = "enum"


@dataclass(frozen=True, slots=True)
class Parametro:
    """Parâmetro de uma ferramenta."""

    nome: str
    tipo: TipoParametro
    descricao: str
    obrigatorio: bool = False
    opcoes: tuple[str, ...] = ()
    minimo: int | None = None
    maximo: int | None = None


@dataclass(frozen=True, slots=True)
class Especificacao:
    """Ferramenta: nome curto, descrição e parâmetros."""

    nome: str
    titulo: str
    descricao: str
    parametros: tuple[Parametro, ...] = field(default_factory=tuple)

    def assinatura(self) -> str:
        """Linha compacta para o catálogo da IA de decisão."""
        partes = []
        for p in self.parametros:
            tipo = "|".join(p.opcoes) if p.opcoes else p.tipo.value
            partes.append(f"{p.nome}{'' if p.obrigatorio else '?'}:{tipo}")
        return f"{self.nome}({', '.join(partes)}) - {self.descricao}"


_INICIO = Parametro("start", TipoParametro.TEXTO, f"Start: {FORMATO_AJUDA}")
_FIM = Parametro(
    "end", TipoParametro.TEXTO, "End, inclusive. Omit = until now (keywords keep their own range). One day: end=start"
)
_GRUPO = Parametro(
    "group",
    TipoParametro.OPCAO,
    "Row grouping; auto picks by range",
    opcoes=tuple(a.value for a in Agrupamento),
)
_LIMITE = Parametro("limit", TipoParametro.INTEIRO, "Max rows", minimo=1, maximo=100)

BUSCAR = Especificacao(
    nome="find",
    titulo="Find entities",
    descricao="Find exposed entities by name/area/domain; returns id, name, state, unit.",
    parametros=(
        Parametro("query", TipoParametro.TEXTO, "Name or words, e.g. 'kitchen temperature'"),
        Parametro("domain", TipoParametro.TEXTO, "Domain filter, e.g. sensor, light"),
        Parametro("area", TipoParametro.TEXTO, "Area name filter"),
        _LIMITE,
    ),
)

ENERGIA = Especificacao(
    nome="energy",
    titulo="Energy report",
    descricao=(
        "Energy dashboard totals (kWh) for any period: solar, grid_in, grid_out, "
        "batt_in, batt_out, home (consumption) and tracked devices."
    ),
    parametros=(_INICIO, _FIM, _GRUPO),
)

ESTATISTICAS = Especificacao(
    nome="stats",
    titulo="Sensor statistics",
    descricao="Long-term statistics of sensors: change for meters, mean/min/max for measurements.",
    parametros=(
        Parametro("entities", TipoParametro.LISTA, "Entity ids or names", obrigatorio=True),
        _INICIO,
        _FIM,
        _GRUPO,
    ),
)

HISTORICO = Especificacao(
    nome="history",
    titulo="State history",
    descricao="State timeline of one entity: time per state, number of changes, last changes.",
    parametros=(
        Parametro("entity", TipoParametro.TEXTO, "Entity id or name", obrigatorio=True),
        _INICIO,
        _FIM,
    ),
)

DIARIO = Especificacao(
    nome="logbook",
    titulo="Logbook",
    descricao="Logbook events (what changed and when) for exposed entities.",
    parametros=(
        _INICIO,
        _FIM,
        Parametro("entity", TipoParametro.TEXTO, "Entity id or name filter"),
        Parametro("area", TipoParametro.TEXTO, "Area name filter"),
        _LIMITE,
    ),
)

PERGUNTAR = Especificacao(
    nome="ask",
    titulo="Ask home data",
    descricao=(
        "Answer questions about past data of the home: energy, sensor history and "
        "statistics, logbook. Pass the full question including dates."
    ),
    parametros=(Parametro("question", TipoParametro.TEXTO, "The user's question", obrigatorio=True),),
)

DIRETAS: tuple[Especificacao, ...] = (BUSCAR, ENERGIA, ESTATISTICAS, HISTORICO, DIARIO)
POR_NOME = {e.nome: e for e in (*DIRETAS, PERGUNTAR)}


def texto_catalogo(especificacoes: tuple[Especificacao, ...]) -> str:
    """Catálogo em poucas linhas para a IA de decisão."""
    return "\n".join(e.assinatura() for e in especificacoes)


class ArgumentoInvalido(ValueError):
    """Argumento fora do contrato da especificação."""


def validar(especificacao: Especificacao, argumentos: dict) -> dict:
    """Valida/normaliza argumentos contra a especificação (usado no roteamento)."""
    saida: dict = {}
    conhecidos = {p.nome: p for p in especificacao.parametros}
    for nome in argumentos:
        if nome not in conhecidos:
            raise ArgumentoInvalido(f"{especificacao.nome}: unknown arg '{nome}'")
    for p in especificacao.parametros:
        valor = argumentos.get(p.nome)
        if valor in (None, "", []):
            if p.obrigatorio:
                raise ArgumentoInvalido(f"{especificacao.nome}: '{p.nome}' required")
            continue
        if p.tipo is TipoParametro.LISTA:
            valor = [valor] if isinstance(valor, str) else [str(v) for v in valor]
        elif p.tipo is TipoParametro.INTEIRO:
            try:
                valor = int(valor)
            except (TypeError, ValueError) as erro:
                raise ArgumentoInvalido(f"{especificacao.nome}: '{p.nome}' must be int") from erro
            if p.minimo is not None:
                valor = max(p.minimo, valor)
            if p.maximo is not None:
                valor = min(p.maximo, valor)
        elif p.tipo is TipoParametro.OPCAO:
            if str(valor) not in p.opcoes:
                raise ArgumentoInvalido(f"{especificacao.nome}: '{p.nome}' must be one of {'|'.join(p.opcoes)}")
            valor = str(valor)
        else:
            valor = str(valor)
        saida[p.nome] = valor
    return saida
