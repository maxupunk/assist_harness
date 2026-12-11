"""Constantes do Assist Harness."""

from enum import StrEnum
from typing import Final

DOMAIN: Final = "assist_harness"
NOME: Final = "Assist Harness"


class Modo(StrEnum):
    """Como as ferramentas aparecem para o modelo principal."""

    DIRETO = "direct"  # cinco ferramentas diretas (sem IA de decisão)
    ROTEADO = "routed"  # uma ferramenta "ask"; a IA de decisão escolhe o resto
    AMBOS = "both"  # diretas + "ask"


CONF_MODO: Final = "mode"
CONF_IA: Final = "decision_entity"
CONF_RESUMIR: Final = "summarize"
CONF_LIMITE_RESUMO: Final = "summarize_over_tokens"
CONF_DESAMBIGUAR: Final = "disambiguate"
CONF_FERRAMENTAS: Final = "tools"
CONF_MAX_LINHAS: Final = "max_rows"
CONF_CASAS: Final = "decimals"
CONF_CACHE: Final = "cache_seconds"

PADROES: Final[dict] = {
    CONF_MODO: Modo.DIRETO.value,
    CONF_IA: None,
    CONF_RESUMIR: False,
    CONF_LIMITE_RESUMO: 400,
    CONF_DESAMBIGUAR: False,
    CONF_MAX_LINHAS: 31,
    CONF_CASAS: 1,
    CONF_CACHE: 60,
}

ASSISTENTE_API: Final = "assist"
SINAL_METRICAS: Final = f"{DOMAIN}_metricas"
