# Assist Harness

Ferramentas de **histórico, estatísticas, energia e diário** para o Assist do Home Assistant, desenhadas para **gastar o mínimo de tokens**. A **IA de decisão** é opcional.

Sem este componente, o modelo de IA do Assist só enxerga o estado *atual* das entidades. Por isso perguntas como "quanto gerei de energia este mês?" ou "quanto tempo o ar ficou ligado ontem?" ficam sem resposta.

## Ferramentas

| Ferramenta | Responde |
|---|---|
| `energy` | Balanço do **painel de Energia** em qualquer período: solar, rede (entrada/saída), bateria, consumo da casa e aparelhos. Lê a configuração do painel, sem nenhum sensor fixo. |
| `stats` | Estatísticas de longo prazo de sensores: variação para medidores (kWh, m³) e média/mín/máx para medições (°C, W, %). |
| `history` | Linha do tempo de uma entidade: horas em cada estado, número de mudanças e últimas mudanças. |
| `logbook` | Eventos do diário, filtráveis por entidade ou área. |
| `find` | Acha entidades por nome, área ou domínio. |

As ferramentas entram **dentro da API Assist** (plataforma `llm`), então não há nada para marcar no agente de conversa. Elas só leem dados e **só enxergam as entidades expostas ao Assist**. As ferramentas `energy` e `logbook` aparecem apenas quando as integrações Energia e Diário estão carregadas.

## Economia de tokens

- **Respostas colunares:** `{"c": [colunas], "r": [linhas], "t": totais}`, em vez de uma lista de objetos que repete as chaves a cada linha. O teste `test_formato_compacto_economiza_tokens` garante que a resposta fica abaixo de 60% do formato verboso.
- **Datas curtas e números arredondados:** o ano sai das datas quando é o mesmo para todas (`"y": 2026`). Colunas vazias somem.
- **Agrupamento automático:** se o período renderia linhas demais, a resposta engrossa sozinha (hora → dia → semana → mês → total) até caber no limite configurado.
- **Períodos em linguagem curta:** `today`, `yesterday`, `-7d`, `last_month`, `2026-12-01`, `01/12/2026`. O modelo não precisa calcular datas nem chamar outra ferramenta para isso.
- **Nomes naturais:** `"temperatura do laboratório"` é resolvido para a entidade. Assim a lista de entidades não precisa ir no contexto.
- **Descrições curtas em inglês** nas ferramentas, que tokenizam melhor. As respostas ao usuário continuam no idioma da conversa.
- **Cache** curto: perguntas repetidas na mesma conversa não reconsultam o banco.
- **Ferramentas desligáveis:** o que você não usa não ocupa espaço no contexto.
- **Medição:** sensores de *chamadas*, *tokens entregues* e *chamadas à IA de decisão*, além do diagnóstico com o custo fixo estimado por turno.

## IA de decisão (opcional)

Escolha qualquer entidade **AI Task**, de preferência um modelo barato e rápido, como Gemini Flash Lite. Ela habilita três recursos:

| Opção | O que faz |
|---|---|
| **Modo roteado** | O modelo principal vê **uma única** ferramenta (`ask`) em vez de cinco schemas. A IA de decisão planeja até 3 chamadas, valida os argumentos contra o catálogo e o harness executa. |
| **Resumir resultados grandes** | No modo roteado, respostas acima do limite são condensadas pela IA de decisão, mantendo números e datas. |
| **Desambiguar** | Quando um nome bate com várias entidades, a IA escolhe em vez de devolver a lista. |

Custo medido no HA real (diagnóstico da integração), em tokens que o harness acrescenta a **todo** turno do modelo principal:

| Modo | Por turno | Quando há pergunta de histórico |
|---|---|---|
| Direto | ~700 | só o resultado compacto (~50–150) |
| Roteado | ~100 | + 1 chamada à IA de decisão (~220 tokens de entrada num modelo barato) |

Use um modelo de **texto** no AI Task: modelos de imagem, como `*-image`, não servem para dados estruturados.

Sem entidade escolhida, tudo funciona no **modo direto**. Se a IA de decisão falhar (cota, rede), a ferramenta devolve um erro curto e a conversa segue.

## Instalação

1. Pela loja do HA (marketplace/HACS): adicione `https://github.com/maxupunk/assist_harness` como repositório personalizado do tipo Integração e instale.
2. Reinicie o Home Assistant.
3. Em **Configurações → Dispositivos e serviços → Adicionar integração**, procure **Assist Harness**. Todas as opções vêm com padrões; é só confirmar.

Requer Home Assistant **2026.12** ou mais novo.

## Arquitetura

```
nucleo/        puro, sem Home Assistant: períodos, tabela compacta, agregação,
               busca de entidades, cache, catálogo das ferramentas, roteador da IA
servicos.py    casos de uso (um por ferramenta), dependem de interfaces (Protocol)
fontes.py      adaptadores do HA: recorder, histórico, diário, Energia, exposição
harness.py     raiz de composição: opções, sessão por turno, cache, métricas
decisao.py     IA de decisão sobre o AI Task
ferramentas.py ferramentas LLM geradas do catálogo (schema e catálogo da IA da mesma fonte)
llm.py         plataforma que injeta as ferramentas na API Assist
```

## Testes

Os testes rodam num container Linux com o mesmo Python e a mesma versão do HA, porque o HA não roda no Windows. Eles cobrem o núcleo, os serviços (com fontes falsas) e a integração com um HA de verdade, incluindo recorder, painel de Energia, histórico e diário.

```sh
./scripts/testar.sh            # todos
./scripts/testar.sh --cov=custom_components/assist_harness
```
