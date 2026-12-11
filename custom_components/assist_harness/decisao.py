"""IA de decisão (opcional) sobre o AI Task do Home Assistant.

Qualquer entidade AI Task serve (Gemini, OpenAI, Ollama...). O ideal é um
modelo barato e rápido: as tarefas aqui são curtas e estruturadas.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Any

import probatio
from homeassistant.components import ai_task
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN
from .nucleo import roteador
from .nucleo.busca import Candidato
from .nucleo.catalogo import Especificacao
from .servicos import ErroFerramenta

_LOGGER = logging.getLogger(__name__)


class IADecisao:
    """Fachada das três tarefas da IA de decisão."""

    def __init__(self, hass: HomeAssistant, entity_id: str, contexto: Context | None, contador: Any) -> None:
        """``contador`` recebe ``registrar_ia()`` a cada chamada (métricas)."""
        self._hass = hass
        self._entity_id = entity_id
        self._contexto = contexto
        self._contador = contador

    async def _gerar(self, tarefa: str, instrucoes: str, estrutura: probatio.Schema | None) -> Any:
        self._contador.registrar_ia(instrucoes)
        try:
            resultado = await ai_task.async_generate_data(
                self._hass,
                task_name=f"{DOMAIN}_{tarefa}",
                entity_id=self._entity_id,
                instructions=instrucoes,
                structure=estrutura,
                context=self._contexto,
            )
        except HomeAssistantError as erro:
            _LOGGER.debug("IA de decisão falhou em %s: %s", tarefa, erro)
            raise ErroFerramenta(f"decision AI unavailable: {erro}") from erro
        return resultado.data

    async def rotear(
        self, pergunta: str, especificacoes: tuple[Especificacao, ...], hoje: str
    ) -> list[roteador.Chamada]:
        """Pergunta → chamadas de ferramenta validadas."""
        nomes = [e.nome for e in especificacoes]
        estrutura = probatio.Schema(
            {
                probatio.Required("calls"): [
                    probatio.Schema({probatio.Required("tool"): probatio.In(nomes), probatio.Required("args"): str})
                ]
            }
        )
        dados = await self._gerar("route", roteador.instrucoes_roteamento(pergunta, especificacoes, hoje), estrutura)
        try:
            return roteador.interpretar_roteamento(dados, nomes)
        except ValueError as erro:
            raise ErroFerramenta(str(erro)) from erro

    async def resumir(self, pergunta: str, dados: Mapping[str, Any], max_palavras: int) -> str:
        """Condensa um resultado grande em texto curto com os números."""
        texto = await self._gerar("summarize", roteador.instrucoes_resumo(pergunta, dados, max_palavras), None)
        return str(texto).strip()

    async def escolher(self, texto: str, alternativas: Sequence[Candidato]) -> Candidato | None:
        """Escolhe a entidade entre alternativas ambíguas."""
        ids = [c.entity_id for c in alternativas]
        estrutura = probatio.Schema({probatio.Required("entity_id"): probatio.In([*ids, roteador.NENHUMA])})
        try:
            dados = await self._gerar("disambiguate", roteador.instrucoes_escolha(texto, alternativas), estrutura)
        except ErroFerramenta:
            return None
        escolhido = dados.get("entity_id") if isinstance(dados, Mapping) else None
        return next((c for c in alternativas if c.entity_id == escolhido), None)
