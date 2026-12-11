"""Ferramentas LLM: adaptadores finos entre o catálogo e a sessão.

O schema de parâmetros é gerado do catálogo (``nucleo.catalogo``), a mesma
fonte usada pela IA de decisão — nada é descrito duas vezes.
"""

from __future__ import annotations

from typing import override

import probatio
from homeassistant.core import HomeAssistant
from homeassistant.helpers.llm import LLMContext, Tool, ToolAnnotations, ToolInput, ToolResult

from .const import DOMAIN
from .harness import Sessao
from .nucleo.catalogo import PERGUNTAR, Especificacao, Parametro, TipoParametro

_SOMENTE_LEITURA = ToolAnnotations(read_only=True, destructive=False, idempotent=True, open_world=False)


def _validador(p: Parametro) -> object:
    if p.tipo is TipoParametro.LISTA:
        return [str]
    if p.tipo is TipoParametro.INTEIRO:
        return probatio.All(probatio.Coerce(int), probatio.Range(min=p.minimo, max=p.maximo))
    if p.tipo is TipoParametro.OPCAO:
        return probatio.In(list(p.opcoes))
    return str


def schema(especificacao: Especificacao) -> probatio.Schema:
    """Schema probatio a partir da especificação."""
    campos = {}
    for p in especificacao.parametros:
        marcador = probatio.Required if p.obrigatorio else probatio.Optional
        campos[marcador(p.nome, description=p.descricao)] = _validador(p)
    return probatio.Schema(campos)


def nome_ferramenta(especificacao: Especificacao) -> str:
    """Nome com o prefixo exigido pelo HA (``dominio__nome``)."""
    return f"{DOMAIN}__{especificacao.nome}"


class _FerramentaBase(Tool):
    """Base comum: nome, descrição e schema vindos da especificação."""

    annotations = _SOMENTE_LEITURA
    integration = DOMAIN

    def __init__(self, especificacao: Especificacao, sessao: Sessao) -> None:
        """Liga a especificação à sessão do turno."""
        self.especificacao = especificacao
        self.name = nome_ferramenta(especificacao)
        self.title = especificacao.titulo
        self.description = especificacao.descricao
        self.parameters = schema(especificacao)
        self._sessao = sessao


class FerramentaDireta(_FerramentaBase):
    """Ferramenta que executa um serviço diretamente."""

    @override
    async def async_call(self, hass: HomeAssistant, tool_input: ToolInput, llm_context: LLMContext) -> ToolResult:
        """Executa o serviço correspondente."""
        dados, erro = await self._sessao.executar(self.especificacao.nome, tool_input.tool_args)
        return ToolResult(data=dados, error=erro)


class FerramentaPerguntar(_FerramentaBase):
    """Ferramenta única do modo roteado."""

    def __init__(self, sessao: Sessao) -> None:
        """Usa a especificação ``ask``."""
        super().__init__(PERGUNTAR, sessao)

    @override
    async def async_call(self, hass: HomeAssistant, tool_input: ToolInput, llm_context: LLMContext) -> ToolResult:
        """Delega o planejamento à IA de decisão."""
        dados, erro = await self._sessao.perguntar(str(tool_input.tool_args.get("question", "")))
        return ToolResult(data=dados, error=erro)
