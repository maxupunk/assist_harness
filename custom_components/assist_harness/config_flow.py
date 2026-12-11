"""Configuração pela tela: um único formulário, o mesmo na criação e nas opções.

Tudo tem padrão sensato; o usuário só precisa confirmar. A IA de decisão é
opcional: sem entidade AI Task escolhida, o harness funciona no modo direto.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, override

import probatio
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlowWithReload
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import selector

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
    DOMAIN,
    NOME,
    PADROES,
    Modo,
)
from .nucleo.catalogo import DIRETAS

SECAO_IA = "decision_ai"
SECAO_AVANCADO = "advanced"
_NOMES = [e.nome for e in DIRETAS]


def _numero(minimo: int, maximo: int, passo: int = 1, unidade: str | None = None) -> selector.NumberSelector:
    config = selector.NumberSelectorConfig(min=minimo, max=maximo, step=passo, mode=selector.NumberSelectorMode.BOX)
    if unidade:
        config["unit_of_measurement"] = unidade
    return selector.NumberSelector(config)


def _schema() -> probatio.Schema:
    """Formulário com seções: ferramentas, IA de decisão (opcional) e avançado."""
    return probatio.Schema(
        {
            probatio.Required(CONF_FERRAMENTAS, default=_NOMES): selector.SelectSelector(
                selector.SelectSelectorConfig(options=_NOMES, multiple=True, translation_key=CONF_FERRAMENTAS)
            ),
            probatio.Required(SECAO_IA): section(
                probatio.Schema(
                    {
                        probatio.Optional(CONF_IA): selector.EntitySelector(
                            selector.EntitySelectorConfig(domain="ai_task")
                        ),
                        probatio.Required(CONF_MODO, default=PADROES[CONF_MODO]): selector.SelectSelector(
                            selector.SelectSelectorConfig(options=[m.value for m in Modo], translation_key=CONF_MODO)
                        ),
                        probatio.Required(CONF_RESUMIR, default=PADROES[CONF_RESUMIR]): bool,
                        probatio.Required(CONF_DESAMBIGUAR, default=PADROES[CONF_DESAMBIGUAR]): bool,
                    }
                ),
                {"collapsed": False},
            ),
            probatio.Required(SECAO_AVANCADO): section(
                probatio.Schema(
                    {
                        probatio.Required(CONF_MAX_LINHAS, default=PADROES[CONF_MAX_LINHAS]): _numero(5, 100),
                        probatio.Required(CONF_CASAS, default=PADROES[CONF_CASAS]): _numero(0, 3),
                        probatio.Required(CONF_CACHE, default=PADROES[CONF_CACHE]): _numero(0, 3600, 10, "s"),
                        probatio.Required(CONF_LIMITE_RESUMO, default=PADROES[CONF_LIMITE_RESUMO]): _numero(
                            100, 4000, 50
                        ),
                    }
                ),
                {"collapsed": True},
            ),
        }
    )


def achatar(entrada: Mapping[str, Any]) -> dict[str, Any]:
    """Seções do formulário → opções planas (inteiros onde cabe)."""
    plano: dict[str, Any] = {}
    for chave, valor in entrada.items():
        if chave in (SECAO_IA, SECAO_AVANCADO) and isinstance(valor, Mapping):
            plano.update(valor)
        else:
            plano[chave] = valor
    for chave in (CONF_MAX_LINHAS, CONF_CASAS, CONF_CACHE, CONF_LIMITE_RESUMO):
        if chave in plano:
            plano[chave] = int(plano[chave])
    plano.setdefault(CONF_IA, None)
    return plano


def agrupar(opcoes: Mapping[str, Any]) -> dict[str, Any]:
    """Opções planas → valores sugeridos por seção (para reabrir o formulário)."""
    valores = {**PADROES, CONF_FERRAMENTAS: _NOMES, **opcoes}
    ia = {k: valores[k] for k in (CONF_MODO, CONF_RESUMIR, CONF_DESAMBIGUAR)}
    if valores.get(CONF_IA):
        ia[CONF_IA] = valores[CONF_IA]
    return {
        CONF_FERRAMENTAS: valores[CONF_FERRAMENTAS],
        SECAO_IA: ia,
        SECAO_AVANCADO: {k: valores[k] for k in (CONF_MAX_LINHAS, CONF_CASAS, CONF_CACHE, CONF_LIMITE_RESUMO)},
    }


def validar(opcoes: Mapping[str, Any]) -> dict[str, str]:
    """Erros do formulário (chaves de tradução)."""
    erros: dict[str, str] = {}
    if not opcoes.get(CONF_FERRAMENTAS):
        erros["base"] = "sem_ferramentas"
    elif not opcoes.get(CONF_IA) and (
        opcoes.get(CONF_MODO, Modo.DIRETO) != Modo.DIRETO or opcoes.get(CONF_RESUMIR) or opcoes.get(CONF_DESAMBIGUAR)
    ):
        erros["base"] = "ia_obrigatoria"
    return erros


class _Formulario:
    """Comportamento compartilhado entre o fluxo de criação e o de opções (DRY)."""

    def _mostrar(self, step_id: str, atuais: Mapping[str, Any], erros: dict[str, str]) -> ConfigFlowResult:
        return self.async_show_form(  # type: ignore[attr-defined]
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(_schema(), agrupar(atuais)),  # type: ignore[attr-defined]
            errors=erros,
        )


class HarnessConfigFlow(_Formulario, ConfigFlow, domain=DOMAIN):
    """Criação (instância única)."""

    VERSION = 1

    @override
    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Único passo: confirmar ou ajustar as opções."""
        erros: dict[str, str] = {}
        atuais: Mapping[str, Any] = {}
        if user_input is not None:
            atuais = achatar(user_input)
            if not (erros := validar(atuais)):
                return self.async_create_entry(title=NOME, data={}, options=atuais)
        return self._mostrar("user", atuais, erros)

    @staticmethod
    @callback
    @override
    def async_get_options_flow(config_entry: ConfigEntry) -> OpcoesFlow:
        """Fluxo de opções."""
        return OpcoesFlow()


class OpcoesFlow(_Formulario, OptionsFlowWithReload):
    """Opções: o mesmo formulário, recarregando a entrada ao salvar."""

    @override
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Mostra/salva as opções."""
        erros: dict[str, str] = {}
        atuais: Mapping[str, Any] = self.config_entry.options
        if user_input is not None:
            atuais = achatar(user_input)
            if not (erros := validar(atuais)):
                return self.async_create_entry(data=atuais)
        return self._mostrar("init", atuais, erros)
