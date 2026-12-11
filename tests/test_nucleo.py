"""Testes do núcleo puro (períodos, tabela, agregação, busca, cache, catálogo, roteador)."""

from datetime import datetime, timedelta, timezone

import pytest

from custom_components.assist_harness.nucleo import energia as en
from custom_components.assist_harness.nucleo.agregacao import (
    Agrupamento,
    Ponto,
    agrupamento_efetivo,
    agrupar_media,
    agrupar_variacao,
    chave_grupo,
    periodo_base,
)
from custom_components.assist_harness.nucleo.busca import Candidato, buscar, normalizar, resolver
from custom_components.assist_harness.nucleo.cache import CacheTTL, chave
from custom_components.assist_harness.nucleo.catalogo import (
    DIRETAS,
    ENERGIA,
    ESTATISTICAS,
    ArgumentoInvalido,
    texto_catalogo,
    validar,
)
from custom_components.assist_harness.nucleo.linha_tempo import Mudanca, resumir
from custom_components.assist_harness.nucleo.periodo import Intervalo, PeriodoInvalido, resolver_intervalo
from custom_components.assist_harness.nucleo.roteador import (
    instrucoes_roteamento,
    interpretar_roteamento,
)
from custom_components.assist_harness.nucleo.tabela import (
    Tabela,
    arredondar,
    encurtar_rotulos,
    tamanho_tokens,
    totais,
)

FUSO = timezone(timedelta(hours=-3))
AGORA = datetime(2026, 12, 11, 18, 30, tzinfo=FUSO)


def d(ano, mes, dia, hora=0):
    return datetime(ano, mes, dia, hora, tzinfo=FUSO)


# --- período ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("inicio", "fim", "esperado_ini", "esperado_fim"),
    [
        ("today", None, d(2026, 12, 11), AGORA),
        ("hoje", None, d(2026, 12, 11), AGORA),
        ("yesterday", None, d(2026, 12, 10), d(2026, 12, 11)),
        ("-7d", None, d(2026, 12, 4), AGORA),
        ("2026-12-01", None, d(2026, 12, 1), AGORA),
        ("2026-12-01", "2026-12-01", d(2026, 12, 1), d(2026, 12, 2)),
        ("2026-12-01", "2026-12-03", d(2026, 12, 1), d(2026, 12, 4)),
        ("01/12/2026", "today", d(2026, 12, 1), AGORA),
        ("week", None, d(2026, 12, 7), AGORA),
        ("last_week", None, d(2026, 11, 30), d(2026, 12, 7)),
        ("month", None, d(2026, 12, 1), AGORA),
        ("last_month", None, d(2026, 11, 1), d(2026, 12, 1)),
        ("mes passado", None, d(2026, 11, 1), d(2026, 12, 1)),
        ("2026-11", None, d(2026, 11, 1), AGORA),
        ("2026-11", "2026-11", d(2026, 11, 1), d(2026, 12, 1)),
        ("year", None, d(2026, 1, 1), AGORA),
        (None, None, d(2026, 12, 11), AGORA),
    ],
)
def test_resolver_intervalo(inicio, fim, esperado_ini, esperado_fim):
    assert resolver_intervalo(inicio, fim, AGORA) == Intervalo(esperado_ini, esperado_fim)


def test_horas_relativas():
    intervalo = resolver_intervalo("-12h", None, AGORA)
    assert intervalo.inicio == AGORA - timedelta(hours=12)


@pytest.mark.parametrize(("inicio", "fim"), [("ontem de manhã", None), ("today", "xx"), ("2027-01-01", None)])
def test_periodo_invalido(inicio, fim):
    with pytest.raises(PeriodoInvalido):
        resolver_intervalo(inicio, fim, AGORA)


# --- tabela ----------------------------------------------------------------


def test_arredondar():
    assert arredondar(12.345, 1) == 12.3
    assert arredondar(1234.6, 1) == 1235
    assert arredondar(2.0, 0) == 2
    assert arredondar("x", 1) == "x"
    assert arredondar(None, 1) is None


def test_tabela_remove_colunas_vazias_e_compacta():
    t = Tabela(["d", "a", "b", "c"], [["01", 1.26, 0, None], ["02", 2.0, None, 0]])
    t.remover_colunas_vazias()
    assert t.como_dict(1) == {"c": ["d", "a"], "r": [["01", 1.3], ["02", 2.0]]}


def test_encurtar_rotulos_mesmo_ano():
    assert encurtar_rotulos(["2026-12-01", "2026-12-02"]) == (["12-01", "12-02"], 2026)
    assert encurtar_rotulos(["2025-12-31", "2026-01-01"])[1] is None
    assert encurtar_rotulos(["total"]) == (["total"], None)


def test_totais():
    assert totais(["d", "a", "b"], [["x", 1.0, None], ["y", 2.25, 3.0]], 1) == {"a": 3.2, "b": 3.0}


def test_formato_compacto_economiza_tokens():
    """A tabela colunar custa bem menos que a lista de objetos equivalente."""
    linhas = [[f"2026-12-{i:02}", 19.123 + i, 2.5, 8.75] for i in range(1, 32)]
    verboso = [{"date": r[0], "solar": r[1], "grid_in": r[2], "home": r[3]} for r in linhas]
    rotulos, ano = encurtar_rotulos([r[0] for r in linhas])
    compacto = Tabela(["d", "solar", "grid_in", "home"], [[c, *r[1:]] for c, r in zip(rotulos, linhas, strict=True)])
    compacto.extras = {"y": ano}
    assert tamanho_tokens(compacto.como_dict(1)) < 0.6 * tamanho_tokens({"rows": verboso})


# --- agregação -------------------------------------------------------------


def test_agrupamento_auto_e_engrossar():
    assert agrupamento_efetivo(Intervalo(d(2026, 12, 11), AGORA), Agrupamento.AUTO, 31) is Agrupamento.HORA
    # 42 h por hora passa de 31 linhas: vira dia
    assert agrupamento_efetivo(Intervalo(d(2026, 12, 10), AGORA), Agrupamento.AUTO, 31) is Agrupamento.DIA
    assert agrupamento_efetivo(Intervalo(d(2026, 12, 1), AGORA), Agrupamento.AUTO, 31) is Agrupamento.DIA
    assert agrupamento_efetivo(Intervalo(d(2026, 1, 1), AGORA), Agrupamento.AUTO, 31) is Agrupamento.MES
    # pediu dia num ano inteiro: engrossa até caber em 31 linhas
    assert agrupamento_efetivo(Intervalo(d(2026, 1, 1), AGORA), Agrupamento.DIA, 31) is Agrupamento.MES
    assert agrupamento_efetivo(Intervalo(d(2020, 1, 1), AGORA), Agrupamento.MES, 31) is Agrupamento.TOTAL


def test_periodo_base():
    assert periodo_base(Intervalo(d(2026, 12, 11), AGORA), Agrupamento.AUTO) == "hour"
    assert periodo_base(Intervalo(d(2026, 12, 1), AGORA), Agrupamento.SEMANA) == "day"
    assert periodo_base(Intervalo(d(2026, 1, 1), AGORA), Agrupamento.MES) == "month"


def test_chave_grupo():
    momento = d(2026, 12, 10, 15)  # quinta-feira
    assert chave_grupo(momento, Agrupamento.HORA) == "2026-12-10 15"
    assert chave_grupo(momento, Agrupamento.SEMANA) == "2026-12-07"
    assert chave_grupo(momento, Agrupamento.MES) == "2026-12"
    assert chave_grupo(momento, Agrupamento.TOTAL) == "total"


def test_agrupar_variacao_e_media():
    pontos = [Ponto(d(2026, 12, 1), variacao=1.5), Ponto(d(2026, 12, 2), variacao=2.0), Ponto(d(2026, 12, 2))]
    assert agrupar_variacao(pontos, Agrupamento.TOTAL) == {"total": 3.5}
    medias = [
        Ponto(d(2026, 12, 1), media=20, minimo=18, maximo=25),
        Ponto(d(2026, 12, 2), media=22, minimo=19, maximo=24),
    ]
    assert agrupar_media(medias, Agrupamento.TOTAL) == {"total": (21.0, 18, 25)}


# --- busca -----------------------------------------------------------------

CANDIDATOS = [
    Candidato("sensor.lab_temp", "Temperatura Laboratório", "Laboratório", ("temp lab",), "24.1", "°C"),
    Candidato("sensor.cozinha_temp", "Temperatura Cozinha", "Cozinha", (), "26", "°C"),
    Candidato("light.cozinha", "Luz Cozinha", "Cozinha", (), "on"),
    Candidato("sensor.bateria_soc", "Carga da bateria", None, ("SOC da bateria",), "52", "%"),
]


def test_normalizar():
    assert normalizar("Laboratório - Temp.") == "laboratorio temp"


def test_buscar_por_nome_area_e_dominio():
    assert buscar("temperatura laboratorio", CANDIDATOS)[0].entity_id == "sensor.lab_temp"
    assert [c.entity_id for c in buscar("", CANDIDATOS, area="cozinha")] == ["light.cozinha", "sensor.cozinha_temp"]
    assert [c.entity_id for c in buscar("cozinha", CANDIDATOS, dominio="light")] == ["light.cozinha"]


def test_resolver_exato_apelido_e_ambiguo():
    assert resolver("sensor.cozinha_temp", CANDIDATOS).entidade.entity_id == "sensor.cozinha_temp"
    assert resolver("SOC da bateria", CANDIDATOS).entidade.entity_id == "sensor.bateria_soc"
    ambigua = resolver("temperatura", CANDIDATOS)
    assert ambigua.ambigua and {c.entity_id for c in ambigua.alternativas} >= {"sensor.lab_temp", "sensor.cozinha_temp"}
    assert resolver("piscina", CANDIDATOS).entidade is None


# --- cache -----------------------------------------------------------------


def test_cache_ttl_e_lru():
    relogio = [0.0]
    cache = CacheTTL(10, maximo=2, relogio=lambda: relogio[0])
    cache.guardar("a", 1)
    assert cache.obter("a") == 1
    relogio[0] = 11
    assert cache.obter("a") is None
    cache.guardar("a", 1)
    cache.guardar("b", 2)
    cache.guardar("c", 3)
    assert cache.obter("a") is None and cache.obter("c") == 3
    assert chave("x", {"b": 1, "a": 2}) == chave("x", {"a": 2, "b": 1})
    desligado = CacheTTL(0)
    desligado.guardar("a", 1)
    assert desligado.obter("a") is None


# --- catálogo e roteador ---------------------------------------------------


def test_catalogo_compacto():
    texto = texto_catalogo(DIRETAS)
    assert texto.count("\n") == len(DIRETAS) - 1
    assert "stats(entities:list" in texto
    assert tamanho_tokens(texto) < 400


def test_validar_argumentos():
    assert validar(ESTATISTICAS, {"entities": "sensor.x", "group": "day"}) == {"entities": ["sensor.x"], "group": "day"}
    with pytest.raises(ArgumentoInvalido):
        validar(ESTATISTICAS, {})
    with pytest.raises(ArgumentoInvalido):
        validar(ENERGIA, {"group": "decade"})
    with pytest.raises(ArgumentoInvalido):
        validar(ENERGIA, {"foo": 1})


def test_roteamento():
    prompt = instrucoes_roteamento("quanto gerei ontem?", DIRETAS, "2026-12-11")
    assert "quanto gerei ontem?" in prompt and "energy(" in prompt
    chamadas = interpretar_roteamento(
        {"calls": [{"tool": "energy", "args": '{"start":"yesterday"}'}]}, ["energy", "stats"]
    )
    assert chamadas[0].ferramenta == "energy" and chamadas[0].argumentos == {"start": "yesterday"}
    assert interpretar_roteamento('{"calls": []}', ["energy"]) == []
    with pytest.raises(ArgumentoInvalido):
        interpretar_roteamento({"calls": [{"tool": "rm", "args": "{}"}]}, ["energy"])


# --- energia e linha do tempo ----------------------------------------------

PREFS = {
    "energy_sources": [
        {"type": "grid", "stat_energy_from": "sensor.imp", "stat_energy_to": "sensor.exp"},
        {"type": "solar", "stat_energy_from": "sensor.pv1"},
        {"type": "solar", "stat_energy_from": "sensor.pv2"},
        {"type": "battery", "stat_energy_from": "sensor.b_out", "stat_energy_to": "sensor.b_in"},
    ],
    "device_consumption": [{"stat_consumption": "sensor.casa_kwh"}, {"stat_consumption": "sensor.ac", "name": "AC"}],
}


def test_mapear_energia():
    mapa = en.mapear(PREFS, {"sensor.casa_kwh": "Casa"})
    assert mapa.colunas[en.SOLAR] == ["sensor.pv1", "sensor.pv2"]
    assert mapa.aparelhos == {"Casa": "sensor.casa_kwh", "AC": "sensor.ac"}
    assert mapa.ordem() == ["solar", "grid_in", "grid_out", "batt_in", "batt_out", "home", "Casa", "AC"]
    assert en.mapear(None).vazio


def test_consumo_casa():
    assert en.consumo_casa({"solar": 20, "grid_in": 2, "grid_out": 10, "batt_in": 5, "batt_out": 3}) == 10
    assert en.consumo_casa({}) is None


def test_linha_tempo_discreta_e_numerica():
    intervalo = Intervalo(d(2026, 12, 11), d(2026, 12, 11, 12))
    discreta = resumir(
        [Mudanca(d(2026, 12, 10, 22), "off"), Mudanca(d(2026, 12, 11, 2), "on"), Mudanca(d(2026, 12, 11, 5), "off")],
        intervalo,
        10,
    )
    assert discreta.duracoes == {"off": 9.0, "on": 3.0} and discreta.mudancas == 2 and not discreta.numerico
    numerica = resumir([Mudanca(d(2026, 12, 11), "20"), Mudanca(d(2026, 12, 11, 6), "30")], intervalo, 10)
    assert numerica.numerico and numerica.minimo == 20 and numerica.maximo == 30 and numerica.media == 25


def test_mapear_energia_bateria_rede_legada_gas_e_casa_medida():
    prefs = {
        "energy_sources": [
            {
                "type": "grid",
                "flow_from": [{"stat_energy_from": "sensor.imp_old"}],
                "flow_to": [{"stat_energy_to": "sensor.exp_old"}],
            },
            {"type": "battery", "stat_energy_from": "sensor.b_out", "stat_energy_to": "sensor.b_in"},
            {"type": "gas", "stat_energy_from": "sensor.gas"},
            {"type": "home", "stat_energy_to": "sensor.casa_total"},
        ],
        "device_consumption": [
            {"stat_consumption": "sensor.a"},
            {"stat_consumption": "sensor.b", "name": "sensor.a"},
            {},
        ],
    }
    mapa = en.mapear(prefs)
    assert mapa.colunas == {
        "grid_in": ["sensor.imp_old"],
        "grid_out": ["sensor.exp_old"],
        "batt_in": ["sensor.b_in"],
        "batt_out": ["sensor.b_out"],
        "gas": ["sensor.gas"],
    }
    assert mapa.casa_medida == ["sensor.casa_total"]
    assert list(mapa.aparelhos) == ["a", "a_2"]


def test_roteamento_respostas_invalidas():
    with pytest.raises(ArgumentoInvalido):
        interpretar_roteamento("não é json", ["energy"])
    with pytest.raises(ArgumentoInvalido):
        interpretar_roteamento({"calls": [{"tool": "energy", "args": "{quebrado"}]}, ["energy"])
    chamadas = interpretar_roteamento({"calls": [{"tool": "energy", "args": {"start": "-7d"}}] * 5}, ["energy"])
    assert len(chamadas) == 3  # no máximo 3 chamadas por pergunta
