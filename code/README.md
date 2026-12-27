# Deployment notes / Notas de implantação

[English guide](../README.md) · [Guia em português](../README.pt-BR.md)

## English

Run [lab.py](../lab.py) in a dedicated sandbox. The operator needs CloudShell, CloudFormation create/describe/list/delete for the lab stack and permission to manage its [resources](stack.py). Scope provisioning to this lab. This includes creating, tagging, attaching inline policies to, passing to Lambda and deleting a generated IAM role, Lambda functions and invocation permissions, DynamoDB tables and TTL settings, log groups and retention, CloudWatch dashboards and alarms, and API Gateway REST APIs, stages, methods, deployments, keys and usage plans. Account setup may require an administrator to enable service-linked roles for tracing.

The client needs execute-api:Invoke for POST /lab/ask, API Gateway read access including the generated key value, lambda:GetFunctionConfiguration, dynamodb:Scan, dynamodb:DeleteItem, dynamodb:DescribeTimeToLive, logs:FilterLogEvents, xray:BatchGetTraces, cloudwatch:GetMetricStatistics, cloudwatch:DescribeAlarms and cloudwatch:DescribeAlarmHistory. Console views need their corresponding list/read permissions. Restrict the key and invoke permissions to the test operator. The [worker](worker.py) calls Bedrock using its own role. Review US cross-Region inference restrictions before deployment.

The public regional endpoint requires both SigV4 and a key. Never log headers. The signed caller can inject faults, so keep this API isolated. The lab uses a shared synthetic tenant and a finite question set. Replace these controls before accepting real traffic. The script has no spending cap. Run only one operator at a time.

## Português

Execute o [lab.py](../lab.py) em uma conta de testes. O operador precisa usar o CloudShell, criar, consultar e excluir a stack pelo CloudFormation e gerenciar os [recursos do exercício](stack.py). Restrinja o acesso ao lab. Isso inclui criar, marcar, configurar políticas inline, passar à Lambda e remover uma função do IAM. Inclui também gerenciar funções Lambda e permissões de invocação, tabela e TTL do DynamoDB, grupos e retenção de logs, painel e alarme do CloudWatch, API REST, estágio, métodos, implantações, chaves e planos de uso do API Gateway. Um administrador pode precisar habilitar funções vinculadas ao serviço para o rastreamento.

Para executar os testes, conceda execute-api:Invoke em POST /lab/ask, leitura da API e do valor da chave gerada, lambda:GetFunctionConfiguration, dynamodb:Scan, dynamodb:DeleteItem, dynamodb:DescribeTimeToLive, logs:FilterLogEvents, xray:BatchGetTraces, cloudwatch:GetMetricStatistics, cloudwatch:DescribeAlarms e cloudwatch:DescribeAlarmHistory. As telas do console também exigem permissões de consulta e listagem. Restrinja a leitura da chave e a invocação ao operador. A [função](worker.py) acessa o Bedrock com sua própria identidade. Verifique as restrições de inferência entre regiões dos EUA antes de começar.

O endpoint regional público exige assinatura SigV4 e chave. Nunca registre os cabeçalhos. O cliente autorizado pode simular falhas. Mantenha a API isolada e use um operador por vez. As perguntas são fixas e o cache é compartilhado por uma única loja fictícia. Remova os controles de teste antes de receber tráfego real. O script não impõe um teto de gastos.
