# ERP Ops Agent

Agente de operações que trabalha sobre um ERP: consulta pedidos e estoque, reserva, avança e cancela pedidos.
Foi construído com o que costuma aparecer quando um agente entra em produção numa empresa: ferramentas
expostas por **MCP**, tarefas chegando por **fila assíncrona**, dados num **PostgreSQL** e **avaliação contínua**
antes de trocar prompt ou modelo.

```mermaid
flowchart LR
    N8N["n8n / sistema legado"] -- POST /tasks --> API["FastAPI"]
    API --> Q[("agent_tasks<br/>PostgreSQL")]
    Q -- "FOR UPDATE SKIP LOCKED" --> W1["worker 1"]
    Q --> W2["worker 2"]
    W1 --> G["LangGraph<br/>agente → guarda → ferramentas"]
    G -- stdio --> MCP["servidor MCP do ERP"]
    MCP --> DB[("pedidos, estoque,<br/>audit_log")]
    G -. traces .-> LS["LangSmith"]
```

## Como funciona

| Parte | Arquivo | O que faz |
|---|---|---|
| Regras do ERP | `src/erp_agent/erp.py` | Reserva tudo ou nada, não cancela pedido enviado, exige motivo, devolve estoque. Toda escrita vai para `audit_log`. |
| Servidor MCP | `src/erp_agent/mcp_server.py` | Publica 7 ferramentas (4 de leitura, 3 de escrita). Qualquer cliente MCP pode usar. |
| Agente | `src/erp_agent/agent.py` | Grafo LangGraph. Um nó de guarda fica entre o LLM e as ferramentas: em **dry-run** nenhuma escrita roda, e há limite de escritas por tarefa. |
| Fila | `src/erp_agent/task_queue.py` | Tabela no PostgreSQL. Vários workers consomem em paralelo sem pegar a mesma tarefa; falhas voltam para a fila até 3 tentativas. |
| API | `src/erp_agent/api.py` | `POST /tasks`, `GET /tasks/{id}`, com API key opcional. |
| n8n | `n8n/erp-agent-workflow.json` | Webhook que cria a tarefa, espera e devolve a resposta do agente. |
| Avaliação | `evals/` | 7 casos (leitura, escrita, erro de estoque, dry-run, multi-passos) com notas por ferramenta, status final e resposta. Roda local ou no LangSmith. |

A decisão principal: **as regras de negócio ficam no código, não no prompt**. Se o modelo pedir para cancelar
um pedido já enviado, o ERP recusa e devolve o motivo; o agente só explica.

## Rodando

```bash
python -m venv .venv && .venv/Scripts/activate      # Linux/Mac: source .venv/bin/activate
pip install -e ".[dev]"
pytest -q                                            # 18 testes, sem precisar de LLM nem de Docker
```

Com PostgreSQL, dois workers e um LLM local (Ollama):

```bash
cp .env.example .env
ollama pull qwen3:4b
docker compose up --build                            # db + api + 2 workers
curl -X POST localhost:8000/tasks -H "content-type: application/json" \
     -d '{"instruction": "Reserve o pedido 1001 se houver estoque"}'
curl localhost:8000/tasks/1
```

n8n: `docker compose --profile n8n up`, abra `localhost:5678` e importe `n8n/erp-agent-workflow.json`.

## Avaliação

```bash
python evals/run_eval.py                 # relatório em evals/report.json
python evals/run_eval.py --langsmith     # cria o dataset e registra o experimento no LangSmith
```

Com `LANGSMITH_TRACING=true`, cada execução do agente aparece no LangSmith com as chamadas de ferramenta,
o `task_id` e a tag `dry-run`/`live`, o que facilita comparar versões antes de cada entrega.

## Testes

- `test_erp.py`: regras de negócio (estoque, cancelamento, transições).
- `test_agent.py`: grafo com um modelo roteirizado; confirma leitura antes de escrita, bloqueio em dry-run e limite de escritas.
- `test_queue_api.py`: API, worker, retentativas.
- `test_mcp.py`: sobe o servidor MCP de verdade e chama ferramentas pelo protocolo.
- `test_postgres.py`: 8 workers concorrentes contra PostgreSQL real, nenhuma tarefa duplicada (precisa de `TEST_DATABASE_URL`).
