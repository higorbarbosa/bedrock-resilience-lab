# Hands-on | Resiliência de APIs no Amazon Bedrock com controle de vazão, cache, circuit breaker e AWS X-Ray

[English](README.md)

Quando um cliente pergunta em quantos dias vai receber uma compra, a equipe de atendimento já conhece o prazo da loja. O desafio é deixar essa informação à mão, tanto para quem conversa pelo chat quanto para o atendente que está no meio de uma ligação.

Um assistente de IA pode consultar as políticas da loja e responder em poucas palavras. Durante uma promoção, centenas de pessoas podem fazer a mesma pergunta. Se o modelo começar a demorar, cada nova tentativa aumenta a carga justamente quando o serviço já está sob pressão. Quais perguntas dá para responder sem chamar o modelo de novo? E quando vale a pena parar de insistir?

## O experimento

Vamos enviar seis perguntas duas vezes pela mesma API assinada. Na primeira rodada, o Amazon Nova Lite responde a todas. Na segunda, vamos aproveitar respostas ainda válidas no DynamoDB. Com uma pergunta sobre garantia, vamos interromper o caminho principal, usar o Nova Micro e acompanhar a volta ao Lite. Ao final, você vai conseguir distinguir um HTTP 429 real na entrada da API de uma falha que simulamos dentro da Lambda.

**Nível** Intermediário · **Duração** 35 a 55 minutos · **Região** Norte da Virgínia, us-east-1 · **Custo estimado** Reserve de US$ 0,01 a US$ 0,50 para uma execução curta com limpeza imediata, antes dos créditos. Repetições, painéis, alarmes, logs, rastros e itens armazenados podem gerar cobranças adicionais.

## Fluxo de requisições entre API Gateway, Lambda e Amazon Bedrock

![A aplicação consulta o cache antes de verificar o circuito. Os dois modelos usam a API Converse do Bedrock.](architecture/resilience-pt.png)

*A aplicação consulta o cache antes de verificar o circuito. Os dois modelos usam a API Converse do Bedrock.* · [SVG editável](architecture/resilience-pt.svg)

1. **CloudShell → API Gateway.** O cliente assina `POST /ask` com SigV4 e envia uma chave de API. O IAM autoriza a chamada. A chave identifica o plano de uso.

2. **API Gateway → Lambda.** A API REST regional pode recusar uma rajada antes de invocar a função. As chamadas aceitas usam integração proxy com a Lambda.

3. **Lambda ↔ DynamoDB.** No modo protegido, uma resposta válida encerra a consulta. Se ela faltar, a função lê o circuito compartilhado e usa gravações condicionais para alterar o estado.

4. **Lambda → Bedrock.** O Lite é o modelo principal. O Micro assume quando as tentativas se esgotam ou o circuito está aberto. Só as respostas do Lite concluídas com `end_turn` entram no cache.

5. **CloudWatch.** A Lambda registra eventos estruturados. O painel também consulta métricas da API, da função e da tabela. Um alarme acompanha erros 4XX da API.

6. **X-Ray.** O estágio e a função enviam amostras de rastreamento. Acompanhe uma requisição entre esses componentes e compare o tempo com o medido pelo cliente.

## Pré-requisitos

- [ ] Entre em uma conta AWS de testes com as [permissões do operador](code/README.md). Você vai criar uma função temporária do IAM. Confira a conta e a região.

- [ ] Em **Amazon Bedrock → Model catalog**, confira o acesso ao Nova Lite e ao Nova Micro v1 e aos [perfis de inferência entre regiões](https://docs.aws.amazon.com/bedrock/latest/userguide/cross-region-inference.html) dos EUA. Confira as restrições da organização e as cotas dos modelos em **Service Quotas**.

- [ ] Selecione **US East (N. Virginia)**. Abra o **CloudShell** na barra superior e use o ambiente padrão com diretório pessoal persistente. Git, Python, boto3, AWS CLI e as credenciais da sessão já estão disponíveis. Não é preciso instalar nada no seu computador.

<details>
<summary>Fluxo em texto</summary>

```mermaid
flowchart LR
    C[CloudShell] -->|SigV4| A[API Gateway]
    A --> L[Lambda]
    L <--> D[DynamoDB]
    L --> B[Bedrock]
    L --> W[CloudWatch]
    A --> X[X-Ray]
    L --> X
```

</details>

## Passo a passo

### 1. Implante a API REST e confira a stack

#### Conhecendo a estrutura do projeto

📂 **bedrock-resilience-lab/**<br>
├─ 📄 [`code/stack.py`](code/stack.py) — define a API<br>
├─ 📄 [`code/worker.py`](code/worker.py) — trata inferência e falhas<br>
└─ 📄 [`lab.py`](lab.py) — implanta e executa testes

☁️ **O que será criado** · `lab.py create` — O API Gateway limita o tráfego, a Lambda processa requisições e o DynamoDB guarda o estado. Os logs do CloudWatch e rastros do X-Ray ajudam a investigar a latência.

Para facilitar a leitura, escolha **Preferences → Largest**. Execute os comandos no mesmo terminal. O [cliente](lab.py) gera um [template do CloudFormation](code/stack.py) e salva o ID da stack em `.lab.json`. Guarde esse arquivo privado até a limpeza. O nome começa com reslab-.

```bash
git clone https://github.com/higorbarbosa/bedrock-resilience-lab.git
cd bedrock-resilience-lab
ls -1
```

Confira se a listagem inclui `code`. Se faltar, confira a pasta com `pwd` antes de continuar.

```bash
python3 --version
aws --version
python3 lab.py create
```

![O CloudFormation criou os 15 recursos. Use python3 lab.py status para consultar esse inventário novamente.](images/stack.png)

*O CloudFormation criou os 15 recursos. Use python3 lab.py status para consultar esse inventário novamente.*

Se a criação demorar, abra **CloudFormation → Stacks → sua stack → Events**. Procure o primeiro evento `CREATE_FAILED`. Evite repetir o comando create.

### 2. Confira os dois controles de entrada da API

```bash
python3 lab.py api
```

![AWS_IAM e a chave de API são obrigatórios. O rastreamento está ativo no estágio e na função.](images/api.png)

*AWS_IAM e a chave de API são obrigatórios. O rastreamento está ativo no estágio e na função.*

Em **API Gateway → APIs → sua API REST → Resources → /ask → POST → Method request**, confira **Authorization** e **API key required**. Desmarcar a exigência da chave retiraria os limites associados a ela. Remover a autorização IAM deixaria apenas a chave, que a AWS desaconselha usar como autenticação. Mantenha ambos ativos.

Abra **Usage plans** e selecione o nome gerado. Rate define a velocidade de reposição dos créditos de requisição. Burst determina quantos créditos podem se acumular. Esses créditos são independentes dos tokens de texto do modelo. Os [limites do plano](https://docs.aws.amazon.com/apigateway/latest/developerguide/api-gateway-api-usage-plans.html) são aplicados em regime de melhor esforço. Não conte com eles para impor um teto de gastos.

![O plano tem uma taxa de duas requisições por segundo e uma capacidade de rajada de três.](images/plan.png)

*O plano tem uma taxa de duas requisições por segundo e uma capacidade de rajada de três.*

### 3. Teste a integração sem chamar o modelo

A associação da chave pode levar alguns minutos. Durante a preparação, vimos respostas 403 e 200 alternadas. Para separar essa fase da medição, envie seis chamadas assinadas. A função devolve HTTP 503 de propósito antes da inferência. Procure `Simulated503` nas seis linhas. Se aparecer 403, pare e confira a configuração.

```bash
python3 lab.py ready
```

![As seis chamadas chegaram à função sem usar tokens do modelo. Elas entram nas métricas 5XX da API.](images/ready.png)

*As seis chamadas chegaram à função sem usar tokens do modelo. Elas entram nas métricas 5XX da API.*

### 4. Meça as mesmas seis requisições duas vezes

Veja `QUESTIONS` em [worker.py](code/worker.py). Cada pergunta em inglês contém uma regra e pede um número. A entrega leva 3 dias, a devolução pode ser feita em até 30 dias e o frete é grátis acima de US$ 50. Repetimos de propósito as perguntas sobre entrega e devolução. Os dois lotes usam os mesmos limites da API, Lite v1, temperatura zero e até 24 tokens de saída.

```bash
python3 lab.py baseline
```

![Todas as requisições chegaram ao Lite, inclusive a terceira pergunta sobre entrega.](images/baseline.png)

*Todas as requisições chegaram ao Lite, inclusive a terceira pergunta sobre entrega.*

Execute o lote protegido uma vez, com a tabela vazia. Acompanhe a coluna de caminho. Um traço na coluna do modelo significa que não houve inferência.

```bash
python3 lab.py protected
```

![Três consultas ao cache devolveram as mesmas respostas em 42, 36 e 38 ms.](images/protected.png)

*Três consultas ao cache devolveram as mesmas respostas em 42, 36 e 38 ms.*

```bash
python3 lab.py state
```

![A tabela guarda três respostas e o circuito em CLOSED. Apenas as respostas têm o atributo expires.](images/cache.png)

*A tabela guarda três respostas e o circuito em CLOSED. Apenas as respostas têm o atributo expires.*

A chave combina o ambiente de demonstração, a versão da política, o modelo e o ID da pergunta. A Lambda verifica a validade a cada leitura porque o [TTL do DynamoDB](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/TTL.html) apaga registros expirados de forma assíncrona. Desativá-lo deixaria registros vencidos na tabela. Em produção, inclua o cliente, o escopo de acesso e todos os dados que influenciam a resposta. Invalide o cache quando a política mudar.

### 5. Compare a latência e o custo dos tokens

```bash
python3 lab.py report
```

![Os dois caminhos devolveram seis respostas HTTP 200. Apenas três chamadas protegidas consumiram tokens.](images/cost.png)

*Os dois caminhos devolveram seis respostas HTTP 200. Apenas três chamadas protegidas consumiram tokens.*

| Seis requisições | Chamadas | Acertos no cache | Tokens de entrada / saída | p50 | p95 | Inferência (USD) |
|---|---:|---:|---:|---:|---:|---:|
| Referência | 6 | 0 | 125 / 21 | 346 ms | 402 ms | 0,00001254 |
| Com proteção | 3 | 3 | 64 / 11 | 197,5 ms | 403 ms | 0,00000648 |

A mediana caiu 42,9%, mas a requisição mais lenta ainda precisou do Lite e de duas leituras no DynamoDB. Com seis amostras, o p95 pelo método do posto mais próximo coincide com o máximo. Executamos primeiro o lote de referência. Para decidir em produção, varie a ordem, reproduza a frequência real de perguntas repetidas e teste com concorrência.

As [12 medições](sample.csv) são de 27 de dezembro de 2026 em us-east-1. Usamos US$ 0,06 por milhão de tokens de entrada e US$ 0,24 por milhão de tokens de saída do Lite. A economia de US$ 0,00000606 desconsidera API, computação, DynamoDB, monitoramento e transferência de dados. Consulte os preços do [Bedrock](https://aws.amazon.com/bedrock/pricing/) e do [CloudWatch](https://aws.amazon.com/cloudwatch/pricing/). Reproduza os cálculos localmente com o comando abaixo.

```bash
python3 code/test_sample.py
```

### 6. Envie uma rajada controlada

Até cinco minutos depois do lote protegido, execute este comando uma vez. Ele dispara 12 consultas simultâneas sobre entrega. Se o cache tiver vencido, as chamadas aceitas poderão invocar o Lite novamente. Aguarde alguns segundos entre experimentos para repor os créditos da API.

```bash
python3 lab.py burst
```

![Seis chamadas chegaram ao cache e seis receberam HTTP 429. A divisão pode variar.](images/burst.png)

*Seis chamadas chegaram ao cache e seis receberam HTTP 429. A divisão pode variar.*

Burst é uma meta, por isso mais de três chamadas podem passar. Mesmo uma resposta em cache depende da admissão pelo API Gateway. Esses erros 429 mostram o controle de entrada da API. Não dá para concluir que a cota do Bedrock se esgotou.

### 7. Diferencie falhas transitórias de falhas persistentes

Agora o cliente quer saber quanto tempo dura a garantia. A resposta correta é 12 meses. O cliente de teste envia um parâmetro que simula uma falha dentro da Lambda antes de chamar o modelo principal. O Bedrock continua disponível. Veja primeiro como a API se comporta sem recuperação.

```bash
python3 lab.py control
```

![O cliente recebeu 503. A única tentativa simulada não chegou ao Bedrock.](images/control.png)

*O cliente recebeu 503. A única tentativa simulada não chegou ao Bedrock.*

```bash
python3 lab.py once
```

![A primeira tentativa falhou localmente. Após uma espera aleatória de 161 ms, o Lite respondeu 12 na única chamada real ao modelo.](images/retry.png)

*A primeira tentativa falhou localmente. Após uma espera aleatória de 161 ms, o Lite respondeu 12 na única chamada real ao modelo.*

A função permite uma nova tentativa com espera aleatória de 0 a 250 ms. Desativamos as repetições automáticas do SDK para o Bedrock para facilitar a contagem. Com mais tentativas, aumente o intervalo máximo exponencialmente, limite esse crescimento e respeite o prazo do cliente. O exemplo repete apenas alguns erros do serviço. Corrija erros de autenticação e entradas inválidas antes de tentar de novo.

### 8. Abra o circuito compartilhado

A resposta sobre garantia entrou no cache. Execute reset agora para a próxima requisição alcançar o trecho que simula a falha. O comando limpa a tabela exclusiva do lab, inclusive o circuito, e mantém as medições locais. Faça os próximos testes em sequência.

```bash
python3 lab.py reset
python3 lab.py fail
```

![As duas tentativas de usar o Lite falharam antes da inferência. O Nova Micro respondeu 12 em uma chamada real de contingência.](images/fallback.png)

*As duas tentativas de usar o Lite falharam antes da inferência. O Nova Micro respondeu 12 em uma chamada real de contingência.*

```bash
python3 lab.py state
```

![O circuito contabilizou uma requisição que esgotou as tentativas. Mesmo com duas falhas internas, permanece em CLOSED.](images/first.png)

*O circuito contabilizou uma requisição que esgotou as tentativas. Mesmo com duas falhas internas, permanece em CLOSED.*

Execute os três comandos juntos. A segunda requisição que esgota as tentativas abre o circuito por 30 segundos. O terceiro comando envia uma requisição sem falha durante esse intervalo.

```bash
python3 lab.py fail
python3 lab.py state
python3 lab.py bypass
```

![A segunda falha também levou ao Micro. A aplicação deixa as respostas de contingência fora do cache.](images/second.png)

*A segunda falha também levou ao Micro. A aplicação deixa as respostas de contingência fora do cache.*

![O circuito está OPEN. O campo until guarda o primeiro instante permitido para o teste de recuperação em segundos Unix.](images/open.png)

*O circuito está OPEN. O campo until guarda o primeiro instante permitido para o teste de recuperação em segundos Unix.*

![Zero tentativas no modelo principal e uma chamada real ao Micro mostram que o circuito aberto pulou o Lite.](images/bypass.png)

*Zero tentativas no modelo principal e uma chamada real ao Micro mostram que o circuito aberto pulou o Lite.*

### 9. Teste a recuperação do serviço

```bash
sleep 31
date -u +%s
python3 lab.py state
```

![O horário atual já ultrapassou until. O estado continua OPEN até chegar uma requisição.](images/deadline.png)

*O horário atual já ultrapassou until. O estado continua OPEN até chegar uma requisição.*

```bash
python3 lab.py recover
python3 lab.py state
```

![O campo probe confirma que esta execução assumiu o estado HALF_OPEN e recebeu uma resposta real do Lite.](images/probe.png)

*O campo probe confirma que esta execução assumiu o estado HALF_OPEN e recebeu uma resposta real do Lite.*

![A versão 4 registra o retorno a CLOSED com o contador de falhas zerado.](images/closed.png)

*A versão 4 registra o retorno a CLOSED com o contador de falhas zerado.*

Abra **DynamoDB → Tables → sua tabela → Explore table items** e escolha **Run**. Compare os dois registros. O cache vence após cinco minutos. O circuito fica na tabela e usa until apenas em OPEN e `HALF_OPEN`.

![A resposta sobre garantia e o estado do circuito usam chaves de partição diferentes.](images/items.png)

*A resposta sobre garantia e o estado do circuito usam chaves de partição diferentes.*

Veja `set_gate` no código da função. Uma [gravação condicional](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/Expressions.ConditionExpressions.html) verifica a versão antes de liberar o teste. Quem perder a disputa usa o Micro. Se o teste falhar após as tentativas previstas, o circuito abre novamente. Neste exemplo, conflitos de gravação podem fazer o contador perder falhas simultâneas. Em produção, trate a concorrência, separe circuitos por dependência e proteja o próprio fallback. Uma indisponibilidade regional pode afetar os dois modelos do Bedrock.

### 10. Reconstrua uma requisição com logs e rastros

```bash
python3 lab.py logs
```

![Acompanhe as linhas de garantia desde a indisponibilidade até a nova tentativa, o fallback e o desvio. A captura antecede a recuperação.](images/logs.png)

*Acompanhe as linhas de garantia desde a indisponibilidade até a nova tentativa, o fallback e o desvio. A captura antecede a recuperação.*

Em **CloudWatch → Logs → Log groups**, abra o grupo /aws/lambda/ seguido do nome da stack. Compare o campo trace com uma requisição do terminal. Attempts conta tentativas no modelo principal, injected conta falhas simuladas e calls conta as chamadas reais ao SDK, inclusive ao Micro. A função omite a pergunta, mas registra a resposta fictícia. Remova dados sensíveis antes de usar informações reais.

```bash
python3 lab.py trace
```

![Três rastros amostrados conectam o estágio da API à Lambda. Os IDs mudam a cada execução.](images/trace.png)

*Três rastros amostrados conectam o estágio da API à Lambda. Os IDs mudam a cada execução.*

Abra **CloudWatch → X-Ray traces → Traces**. Selecione o intervalo do exercício e abra um ID correspondente. Compare o estágio com a função em **Segments Timeline**. Os intervalos se sobrepõem. Somá-los contaria parte do tempo duas vezes.

![O estágio levou 337 ms. O intervalo de 329 ms do serviço Lambda está dentro desse tempo.](images/timeline.png)

*O estágio levou 337 ms. O intervalo de 329 ms do serviço Lambda está dentro desse tempo.*

O [rastreamento ativo](https://docs.aws.amazon.com/lambda/latest/dg/services-xray.html) usa amostragem. Para medir separadamente o tempo do Bedrock e do DynamoDB dentro da função, adicione spans de cliente com OpenTelemetry. A stack habilita os segmentos gerenciados do API Gateway e da Lambda.

### 11. Analise o painel e investigue o alarme

Abra **CloudWatch → Dashboards → nome da stack**. Escolha **1h** e atualize depois de alguns minutos. Compare o volume de requisições, a latência da API, a atividade da função e a capacidade consumida na tabela. Selecione o intervalo da rajada para examinar o pico.

![Os quatro gráficos mostram as métricas dos serviços durante o teste com resolução de um minuto.](images/dashboard.png)

*Os quatro gráficos mostram as métricas dos serviços durante o teste com resolução de um minuto.*

```bash
python3 lab.py metrics
python3 lab.py alarm
```

![A janela de uma hora inclui as tentativas de preparação. A API registrou 55 requisições e a Lambda recebeu 33 invocações.](images/metrics.png)

*A janela de uma hora inclui as tentativas de preparação. A API registrou 55 requisições e a Lambda recebeu 33 invocações.*

Por que a Lambda mostrou zero erros se a API registrou respostas 5XX? A função terminou normalmente e devolveu à integração proxy um objeto com `statusCode` 503. Uma exceção sem tratamento na Lambda teria outro efeito. Os 22 erros de cliente também incluem respostas 403 da preparação. Para contar os seis erros 429, consulte a saída da rajada.

![O primeiro alerta incluiu erros da preparação. Confira os horários antes de atribuir um alarme à rajada.](images/alarm.png)

*O primeiro alerta incluiu erros da preparação. Confira os horários antes de atribuir um alarme à rajada.*

Em **CloudWatch → Alarms → All alarms**, selecione o nome gerado e abra **History**. Uma única resposta 4XX em um minuto já dispara o alarme de demonstração. A falta de dados é tratada como ausência de violação. A stack não envia notificações. Em produção, acompanhe a taxa de erros com volume mínimo de requisições e monitore o throttling do Bedrock separadamente.

![A soma de um minuto ultrapassou o limite. O alarme voltou a OK mais tarde no teste.](images/threshold.png)

*A soma de um minuto ultrapassou o limite. O alarme voltou a OK mais tarde no teste.*

### 12. Remova os recursos

Confira o nome da stack no seu inventário. No diretório original, execute os dois comandos e aguarde `DELETE_COMPLETE`. Se perder o inventário, identifique sua stack pelo nome e horário de criação no CloudFormation e remova-a pelo console.

```bash
python3 lab.py delete
python3 lab.py verify
```

![O CloudFormation confirmou DELETE_COMPLETE para a stack e os 15 recursos, inclusive a chave, a função do IAM, o grupo de logs e o painel.](images/clean.png)

*O CloudFormation confirmou DELETE_COMPLETE para a stack e os 15 recursos, inclusive a chave, a função do IAM, o grupo de logs e o painel.*

Salve as medições que quiser manter e remova o clone descartável do CloudShell. Métricas históricas, rastros e registros da stack seguem os períodos de retenção da AWS.

## Solução de problemas

- **403.** Confira a associação do plano, as permissões da chave, a assinatura SigV4 e `execute-api:Invoke`. Aguarde alguns minutos e repita ready. Se um lote ficar incompleto, renomeie `.lab-results` com um nome novo, execute reset e repita os dois lotes.

- **AccessDeniedException.** Verifique a função do IAM, o acesso ao modelo e as políticas da organização nas regiões de destino. O fallback não resolve falta de permissão.

- **Cache inesperado ou teste ausente.** Execute reset, repita fail duas vezes e chame bypass em até 30 segundos. Aguarde 31 segundos antes de recover. Se faltar um rastro, considere a amostragem e o tempo de ingestão.

- **DELETE_FAILED.** Consulte Events no CloudFormation, resolva a dependência e repita a exclusão antes de descartar o inventário.

## Dicas para o exame AIP-C01

- Um cliente acima da taxa de requisições e um modelo acima da cota de tokens exigem controles diferentes. Identifique primeiro qual serviço gerou o erro.

- Uma nova tentativa trata uma falha transitória na mesma requisição. O circuito compartilhado protege as próximas. O fallback mantém uma alternativa disponível quando ela atende aos requisitos de segurança e qualidade.

- Use métricas para tendências, logs para decisões individuais e rastros para descobrir onde o tempo foi gasto.

## Resumo

Na loja do exercício, três perguntas repetidas dispensaram inferência. Durante a abertura do circuito, o Micro continuou informando os 12 meses de garantia. Antes de levar esse desenho para produção, meça com que frequência as perguntas se repetem e confira se o modelo alternativo responde com a mesma precisão. São essas duas medidas que ajudam a decidir onde vale a pena aplicar cada proteção.
