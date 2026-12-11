"""Casos de uso das ferramentas (um serviço por ferramenta).

Não importam o Home Assistant: recebem as fontes por interface (Protocol), o
que permite testá-los com fontes falsas e trocar a origem dos dados sem mexer
na lógica (inversão de dependência).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from .nucleo import energia as en
from .nucleo.agregacao import (
    Agrupamento,
    Ponto,
    agrupamento_efetivo,
    agrupar_media,
    agrupar_variacao,
    combinar_colunas,
    periodo_base,
)
from .nucleo.busca import Candidato, buscar, resolver
from .nucleo.linha_tempo import Mudanca, resumir
from .nucleo.periodo import Intervalo, PeriodoInvalido, resolver_intervalo
from .nucleo.tabela import Tabela, arredondar, encurtar_rotulos, limitar, totais


class ErroFerramenta(Exception):
    """Erro com mensagem curta, devolvido à IA para ela corrigir a chamada."""


# --- Interfaces das fontes -------------------------------------------------


@dataclass(frozen=True, slots=True)
class Metadado:
    """Metadados de uma estatística."""

    unidade: str | None
    tem_soma: bool
    tem_media: bool
    nome: str | None = None


@dataclass(frozen=True, slots=True)
class Evento:
    """Evento do diário."""

    quando: datetime
    entity_id: str | None
    nome: str
    mensagem: str


class FonteEntidades(Protocol):
    """Entidades expostas ao assistente."""

    def candidatos(self) -> Sequence[Candidato]:
        """Lista de entidades expostas."""


class FonteEstatisticas(Protocol):
    """Estatísticas de longo prazo (recorder)."""

    async def metadados(self, ids: set[str]) -> dict[str, Metadado]:
        """Metadados por statistic_id."""

    async def series(
        self, ids: set[str], intervalo: Intervalo, periodo: str, unidades: Mapping[str, str] | None
    ) -> dict[str, list[Ponto]]:
        """Pontos por statistic_id."""


class FonteHistorico(Protocol):
    """Histórico de estados."""

    async def mudancas(self, entity_id: str, intervalo: Intervalo) -> list[Mudanca]:
        """Mudanças (inclui o estado no início do intervalo)."""


class FonteDiario(Protocol):
    """Diário (logbook)."""

    async def eventos(self, intervalo: Intervalo, entity_ids: list[str]) -> list[Evento]:
        """Eventos em ordem cronológica."""


class FonteEnergia(Protocol):
    """Preferências do painel de Energia."""

    async def preferencias(self) -> Mapping[str, Any] | None:
        """``EnergyManager.data`` ou None."""


Escolher = Callable[[str, Sequence[Candidato]], Awaitable[Candidato | None]]


# --- Configuração comum ----------------------------------------------------


@dataclass(slots=True)
class Ajustes:
    """Ajustes que todas as ferramentas compartilham (vindos das opções)."""

    agora: Callable[[], datetime]
    casas: int = 1
    max_linhas: int = 31
    max_eventos: int = 30


@dataclass(slots=True)
class Resolvedor:
    """Nome/id → entidade exposta, com desambiguação opcional por IA."""

    entidades: FonteEntidades
    escolher: Escolher | None = None
    _cache: dict[str, Candidato] = field(default_factory=dict)

    async def uma(self, texto: str) -> Candidato:
        """Resolve um texto; erro curto com alternativas se não conseguir."""
        if texto in self._cache:
            return self._cache[texto]
        candidatos = self.entidades.candidatos()
        resultado = resolver(texto, candidatos)
        escolhido = resultado.entidade
        if escolhido is None and resultado.ambigua and self.escolher is not None:
            escolhido = await self.escolher(texto, resultado.alternativas)
        if escolhido is None:
            if resultado.alternativas:
                opcoes = ", ".join(f"{c.entity_id} ({c.nome})" for c in resultado.alternativas[:4])
                raise ErroFerramenta(f"'{texto}' ambiguous: {opcoes}")
            raise ErroFerramenta(f"'{texto}' not found among exposed entities; try find")
        self._cache[texto] = escolhido
        return escolhido

    async def varias(self, textos: Sequence[str]) -> list[Candidato]:
        """Resolve vários, mantendo a ordem e sem duplicar."""
        vistos: dict[str, Candidato] = {}
        for t in textos:
            c = await self.uma(t)
            vistos.setdefault(c.entity_id, c)
        return list(vistos.values())


def _intervalo(argumentos: Mapping[str, Any], ajustes: Ajustes) -> Intervalo:
    try:
        return resolver_intervalo(argumentos.get("start"), argumentos.get("end"), ajustes.agora())
    except PeriodoInvalido as erro:
        raise ErroFerramenta(str(erro)) from erro


def _agrupamento(argumentos: Mapping[str, Any]) -> Agrupamento:
    return Agrupamento(argumentos.get("group") or Agrupamento.AUTO)


def _montar_tabela(
    colunas: Sequence[str],
    series: Mapping[str, Mapping[str, float]],
    grupo: Agrupamento,
    ajustes: Ajustes,
    extras: Mapping[str, Any],
    com_total: bool,
) -> dict[str, Any]:
    """Junta séries em tabela compacta (DRY entre energia e estatísticas)."""
    rotulos, linhas = combinar_colunas(series, colunas)
    curtos, ano = encurtar_rotulos(rotulos)
    tabela = Tabela(["d", *colunas], [[r, *linha] for r, linha in zip(curtos, linhas, strict=True)])
    tabela.remover_colunas_vazias()
    tabela.extras = {**extras, "g": grupo.value}
    if ano:
        tabela.extras["y"] = ano
    saida = tabela.como_dict(ajustes.casas)
    if com_total and grupo is not Agrupamento.TOTAL and len(tabela.linhas) > 1:
        saida["t"] = totais(tabela.colunas, tabela.linhas, ajustes.casas)
    if not tabela.linhas:
        saida["note"] = "no data in period"
    return saida


# --- Serviços --------------------------------------------------------------


@dataclass(slots=True)
class ServicoBusca:
    """find: procura entidades expostas."""

    entidades: FonteEntidades
    ajustes: Ajustes

    async def executar(self, argumentos: Mapping[str, Any]) -> dict[str, Any]:
        """Executa a busca."""
        limite = int(argumentos.get("limit") or 10)
        achados = buscar(
            argumentos.get("query") or "",
            self.entidades.candidatos(),
            dominio=argumentos.get("domain"),
            area=argumentos.get("area"),
            limite=limite,
        )
        linhas = [[c.entity_id, c.nome, c.estado, c.unidade, c.area] for c in achados]
        tabela = Tabela(["id", "name", "state", "unit", "area"], linhas)
        tabela.remover_colunas_vazias()
        return tabela.como_dict(self.ajustes.casas)


@dataclass(slots=True)
class ServicoEnergia:
    """energy: balanço do painel de Energia em qualquer período."""

    energia: FonteEnergia
    estatisticas: FonteEstatisticas
    entidades: FonteEntidades
    ajustes: Ajustes

    async def executar(self, argumentos: Mapping[str, Any]) -> dict[str, Any]:
        """Monta o relatório de energia."""
        nomes = {c.entity_id: c.nome for c in self.entidades.candidatos()}
        mapa = en.mapear(await self.energia.preferencias(), nomes)
        if mapa.vazio:
            raise ErroFerramenta("energy dashboard not configured")
        intervalo = _intervalo(argumentos, self.ajustes)
        grupo = agrupamento_efetivo(intervalo, _agrupamento(argumentos), self.ajustes.max_linhas)
        pontos = await self.estatisticas.series(
            mapa.statistic_ids, intervalo, periodo_base(intervalo, grupo), {"energy": "kWh"}
        )
        series: dict[str, dict[str, float]] = {}
        for coluna, ids in mapa.colunas.items():
            for sid in ids:
                for balde, valor in agrupar_variacao(pontos.get(sid, []), grupo).items():
                    series.setdefault(coluna, {})
                    series[coluna][balde] = series[coluna].get(balde, 0.0) + valor
        for rotulo, sid in mapa.aparelhos.items():
            series[rotulo] = agrupar_variacao(pontos.get(sid, []), grupo)
        series[en.CASA] = self._casa(series, mapa, pontos, grupo)
        return _montar_tabela(mapa.ordem(), series, grupo, self.ajustes, {"u": "kWh"}, com_total=True)

    @staticmethod
    def _casa(
        series: Mapping[str, Mapping[str, float]],
        mapa: en.MapaEnergia,
        pontos: Mapping[str, list[Ponto]],
        grupo: Agrupamento,
    ) -> dict[str, float]:
        if mapa.casa_medida:
            casa: dict[str, float] = {}
            for sid in mapa.casa_medida:
                for balde, valor in agrupar_variacao(pontos.get(sid, []), grupo).items():
                    casa[balde] = casa.get(balde, 0.0) + valor
            return casa
        baldes = {b for col in en.COLUNAS_FIXAS for b in series.get(col, {})}
        resultado = {}
        for b in baldes:
            valor = en.consumo_casa({col: series.get(col, {}).get(b) for col in en.COLUNAS_FIXAS})
            if valor is not None:
                resultado[b] = valor
        return resultado


@dataclass(slots=True)
class ServicoEstatisticas:
    """stats: estatísticas de longo prazo de sensores."""

    estatisticas: FonteEstatisticas
    resolvedor: Resolvedor
    ajustes: Ajustes

    async def executar(self, argumentos: Mapping[str, Any]) -> dict[str, Any]:
        """Consulta e agrega as estatísticas pedidas."""
        textos = argumentos.get("entities") or []
        if isinstance(textos, str):
            textos = [textos]
        if not textos:
            raise ErroFerramenta("entities required")
        entidades = await self.resolvedor.varias(textos[:6])
        intervalo = _intervalo(argumentos, self.ajustes)
        grupo = agrupamento_efetivo(intervalo, _agrupamento(argumentos), self.ajustes.max_linhas)
        ids = {c.entity_id for c in entidades}
        metas = await self.estatisticas.metadados(ids)
        sem = [i for i in ids if i not in metas]
        if len(sem) == len(ids):
            raise ErroFerramenta(f"no long-term statistics for {', '.join(sorted(sem))}; try history")
        pontos = await self.estatisticas.series(set(metas), intervalo, periodo_base(intervalo, grupo), None)
        series: dict[str, dict[str, float]] = {}
        colunas: list[str] = []
        unidades: dict[str, str] = {}
        for c in entidades:
            meta = metas.get(c.entity_id)
            if meta is None:
                continue
            curto = c.entity_id.split(".", 1)[1]
            if meta.unidade:
                unidades[curto] = meta.unidade
            if meta.tem_soma:
                series[curto] = agrupar_variacao(pontos.get(c.entity_id, []), grupo)
                colunas.append(curto)
            else:
                for balde, (media, minimo, maximo) in agrupar_media(pontos.get(c.entity_id, []), grupo).items():
                    for sufixo, valor in (("avg", media), ("min", minimo), ("max", maximo)):
                        series.setdefault(f"{curto}.{sufixo}", {})[balde] = valor
                colunas.extend(f"{curto}.{s}" for s in ("avg", "min", "max"))
        extras: dict[str, Any] = {"u": unidades}
        if sem:
            extras["missing"] = sorted(sem)
        so_soma = all(metas[c.entity_id].tem_soma for c in entidades if c.entity_id in metas)
        return _montar_tabela(colunas, series, grupo, self.ajustes, extras, com_total=so_soma)


@dataclass(slots=True)
class ServicoHistorico:
    """history: linha do tempo de uma entidade."""

    historico: FonteHistorico
    resolvedor: Resolvedor
    ajustes: Ajustes

    async def executar(self, argumentos: Mapping[str, Any]) -> dict[str, Any]:
        """Resume o histórico de estados."""
        entidade = await self.resolvedor.uma(str(argumentos.get("entity") or ""))
        intervalo = _intervalo(argumentos, self.ajustes)
        resumo = resumir(await self.historico.mudancas(entidade.entity_id, intervalo), intervalo, 10)
        casas = self.ajustes.casas
        saida: dict[str, Any] = {"id": entidade.entity_id, "now": resumo.atual, "changes": resumo.mudancas}
        if entidade.unidade:
            saida["u"] = entidade.unidade
        if resumo.numerico:
            saida.update(
                min=arredondar(resumo.minimo, casas),
                max=arredondar(resumo.maximo, casas),
                avg=arredondar(resumo.media, casas),
            )
            return saida
        saida["hours"] = {k: arredondar(v, casas) for k, v in sorted(resumo.duracoes.items(), key=lambda kv: -kv[1])}
        mesmo_dia = intervalo.dias <= 1
        formato = "%H:%M" if mesmo_dia else "%m-%d %H:%M"
        saida["last"] = [[m.quando.strftime(formato), m.estado] for m in resumo.ultimas]
        return saida


@dataclass(slots=True)
class ServicoDiario:
    """logbook: eventos do diário das entidades expostas."""

    diario: FonteDiario
    entidades: FonteEntidades
    resolvedor: Resolvedor
    ajustes: Ajustes

    async def executar(self, argumentos: Mapping[str, Any]) -> dict[str, Any]:
        """Lista eventos compactos, mais recentes por último."""
        intervalo = _intervalo(argumentos, self.ajustes)
        if argumentos.get("entity"):
            ids = [(await self.resolvedor.uma(str(argumentos["entity"]))).entity_id]
        else:
            candidatos = self.entidades.candidatos()
            if area := argumentos.get("area"):
                candidatos = buscar("", candidatos, area=area, limite=len(candidatos))
                if not candidatos:
                    raise ErroFerramenta(f"no exposed entities in area '{area}'")
            ids = [c.entity_id for c in candidatos]
        eventos = await self.diario.eventos(intervalo, ids)
        limite = int(argumentos.get("limit") or self.ajustes.max_eventos)
        recentes, omitidos = limitar(eventos[::-1], limite)
        formato = "%H:%M" if intervalo.dias <= 1 else "%m-%d %H:%M"
        linhas = [[e.quando.strftime(formato), e.nome, e.mensagem] for e in reversed(recentes)]
        saida = Tabela(["t", "name", "msg"], linhas).como_dict(self.ajustes.casas)
        if omitidos:
            saida["more"] = omitidos
        return saida
