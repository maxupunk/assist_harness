"""Raiz de composição: liga opções, fontes, serviços, cache, métricas e IA.

``Harness`` vive enquanto a entrada estiver carregada; ``Sessao`` é criada a
cada turno de conversa (por instância da API do LLM) com o contexto daquele
turno — assistente, usuário e idioma.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import llm
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CACHE,
    CONF_CASAS,
    CONF_DESAMBIGUAR,
    CONF_FERRAMENTAS,
    CONF_IA,
    CONF_LIMITE_RESUMO,
    CONF_MAX_LINHAS,
    CONF_MODO,
    CONF_RESUMIR,
    PADROES,
    Modo,
)
from .decisao import IADecisao
from .fontes import FonteDiarioHA, FonteEnergiaHA, FonteEntidadesHA, FonteEstatisticasHA, FonteHistoricoHA
from .metricas import Metricas
from .nucleo import catalogo
from .nucleo.cache import CacheTTL, chave
from .nucleo.catalogo import Especificacao
from .nucleo.tabela import tamanho_tokens
from .servicos import (
    Ajustes,
    ErroFerramenta,
    Resolvedor,
    ServicoBusca,
    ServicoDiario,
    ServicoEnergia,
    ServicoEstatisticas,
    ServicoHistorico,
)

PALAVRAS_RESUMO = 80

# Integração do HA de que cada ferramenta precisa (padrão: recorder).
REQUER = {catalogo.BUSCAR.nome: "homeassistant", catalogo.ENERGIA.nome: "energy", catalogo.DIARIO.nome: "logbook"}


@dataclass(frozen=True, slots=True)
class Opcoes:
    """Opções da entrada já com padrões aplicados."""

    modo: Modo
    ia: str | None
    resumir: bool
    limite_resumo: int
    desambiguar: bool
    ferramentas: tuple[str, ...]
    max_linhas: int
    casas: int
    cache: int

    @classmethod
    def de(cls, dados: Mapping[str, Any]) -> Opcoes:
        """Constrói a partir de ``entry.options``; sem IA, força o modo direto."""
        valores = {**PADROES, **dados}
        ia = valores[CONF_IA] or None
        modo = Modo(valores[CONF_MODO]) if ia else Modo.DIRETO
        nomes_validos = [e.nome for e in catalogo.DIRETAS]
        escolhidas = valores.get(CONF_FERRAMENTAS) or nomes_validos
        return cls(
            modo=modo,
            ia=ia,
            resumir=bool(ia and valores[CONF_RESUMIR]),
            limite_resumo=int(valores[CONF_LIMITE_RESUMO]),
            desambiguar=bool(ia and valores[CONF_DESAMBIGUAR]),
            ferramentas=tuple(n for n in nomes_validos if n in escolhidas),
            max_linhas=int(valores[CONF_MAX_LINHAS]),
            casas=int(valores[CONF_CASAS]),
            cache=int(valores[CONF_CACHE]),
        )

    def especificacoes(self, carregadas: set[str] | frozenset[str]) -> tuple[Especificacao, ...]:
        """Ferramentas habilitadas cujas integrações de origem estão carregadas."""
        return tuple(
            e for e in catalogo.DIRETAS if e.nome in self.ferramentas and REQUER.get(e.nome, "recorder") in carregadas
        )


class Harness:
    """Estado que sobrevive entre conversas: opções, cache e métricas."""

    def __init__(self, hass: HomeAssistant, opcoes: Opcoes) -> None:
        """Monta o harness com as opções da entrada."""
        self.hass = hass
        self.opcoes = opcoes
        self.metricas = Metricas()
        self.cache = CacheTTL(opcoes.cache)

    def sessao(self, llm_context: llm.LLMContext) -> Sessao:
        """Sessão para um turno de conversa."""
        return Sessao(self, llm_context)


class Sessao:
    """Serviços ligados ao contexto de um turno (assistente/usuário)."""

    def __init__(self, harness: Harness, llm_context: llm.LLMContext) -> None:
        """Cria fontes e serviços para este turno."""
        hass = harness.hass
        opcoes = harness.opcoes
        self._harness = harness
        self.ia = IADecisao(hass, opcoes.ia, llm_context.context, harness.metricas) if opcoes.ia else None
        entidades = FonteEntidadesHA(hass, llm_context.assistant)
        estatisticas = FonteEstatisticasHA(hass)
        ajustes = Ajustes(agora=dt_util.now, casas=opcoes.casas, max_linhas=opcoes.max_linhas)
        resolvedor = Resolvedor(entidades, self.ia.escolher if (self.ia and opcoes.desambiguar) else None)
        self._servicos = {
            catalogo.BUSCAR.nome: ServicoBusca(entidades, ajustes),
            catalogo.ENERGIA.nome: ServicoEnergia(FonteEnergiaHA(hass), estatisticas, entidades, ajustes),
            catalogo.ESTATISTICAS.nome: ServicoEstatisticas(estatisticas, resolvedor, ajustes),
            catalogo.HISTORICO.nome: ServicoHistorico(FonteHistoricoHA(hass), resolvedor, ajustes),
            catalogo.DIARIO.nome: ServicoDiario(FonteDiarioHA(hass), entidades, resolvedor, ajustes),
        }
        # Exposição faz parte da chave: assistentes diferentes não compartilham cache.
        self._escopo = llm_context.assistant
        self.especificacoes = opcoes.especificacoes(frozenset(hass.config.components))

    async def executar(self, nome: str, argumentos: Mapping[str, Any]) -> tuple[dict[str, Any], bool]:
        """Executa uma ferramenta direta; devolve (dados, erro)."""
        k = chave(f"{self._escopo}:{nome}", argumentos)
        if (guardado := self._harness.cache.obter(k)) is not None:
            self._harness.metricas.registrar(nome, guardado, cache=True)
            return guardado, False
        try:
            dados = await self._servicos[nome].executar(argumentos)
        except ErroFerramenta as erro:
            dados = {"error": str(erro)}
            self._harness.metricas.registrar(nome, dados, erro=True)
            return dados, True
        self._harness.cache.guardar(k, dados)
        self._harness.metricas.registrar(nome, dados)
        return dados, False

    async def perguntar(self, pergunta: str) -> tuple[dict[str, Any], bool]:
        """Modo roteado: a IA de decisão planeja, o harness executa."""
        if self.ia is None:  # pragma: no cover - garantido pelas opções
            return {"error": "decision AI not configured"}, True
        opcoes = self._harness.opcoes
        try:
            chamadas = await self.ia.rotear(pergunta, self.especificacoes, dt_util.now().strftime("%Y-%m-%d %a"))
        except ErroFerramenta as erro:
            return {"error": str(erro)}, True
        if not chamadas:
            return {"note": "no home data tool applies"}, False
        resultados: dict[str, Any] = {}
        for i, c in enumerate(chamadas):
            dados, _ = await self.executar(c.ferramenta, c.argumentos)
            rotulo = c.ferramenta if c.ferramenta not in resultados else f"{c.ferramenta}{i + 1}"
            resultados[rotulo] = {"args": c.argumentos, **dados}
        if opcoes.resumir and tamanho_tokens(resultados) > opcoes.limite_resumo:
            try:
                return {"summary": await self.ia.resumir(pergunta, resultados, PALAVRAS_RESUMO)}, False
            except ErroFerramenta:
                pass  # sem resumo, devolve os dados compactos
        return resultados, False
