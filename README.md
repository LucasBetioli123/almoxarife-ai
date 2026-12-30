# ERP Ops Agent

[![ci](https://github.com/LucasBetioli123/erp-ops-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/LucasBetioli123/erp-ops-agent/actions/workflows/ci.yml)

Agente de operações que trabalha sobre um ERP: consulta pedidos e estoque, reserva, avança e cancela pedidos.
As ferramentas são expostas por **MCP**, as tarefas chegam por uma **fila assíncrona**, os dados ficam num
**PostgreSQL** e há uma **avaliação** para rodar antes de trocar prompt ou modelo. O ERP é simulado, com cinco
pedidos de exemplo.

**Stack:** Python 3.11+, LangGraph, MCP, FastAPI, SQLAlchemy, PostgreSQL 16, LangSmith, n8n, Docker Compose.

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

**Vários workers no mesmo pedido.** Cada escrita trava a linha do pedido e as dos produtos (`SELECT ... FOR UPDATE`,
sempre na mesma ordem). Se dois workers tentam reservar o pedido 1001 ao mesmo tempo, um reserva e o outro recebe
"só pedidos 'novo' podem ser reservados". O estoque sai uma vez só.

## Rodando

```bash
python -m venv .venv && .venv/Scripts/activate      # Linux/Mac: source .venv/bin/activate
pip install -e ".[dev]"
pytest -q                                            # 18 testes, sem LLM nem Docker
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

A API responde na hora com a tarefa `pending`. Quando um worker termina, ela fica assim (o texto de `result`
depende do modelo):

```json
{
  "id": 1,
  "status": "done",
  "instruction": "Reserve o pedido 1001 se houver estoque",
  "dry_run": false,
  "attempts": 1,
  "result": "Pedido 1001 reservado.",
  "tool_calls": [{"name": "reserve_order", "args": {"order_id": 1001}}],
  "error": null
}
```

Com `"dry_run": true` no corpo do `POST`, o agente consulta e planeja, mas nenhuma escrita roda.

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
- `test_postgres.py`: 3 testes com 8 threads contra PostgreSQL real: nenhuma tarefa é pega duas vezes, nenhum pedido
  é reservado ou cancelado duas vezes, nenhuma devolução de estoque se perde.

Os testes de PostgreSQL só rodam com `TEST_DATABASE_URL` definido (o CI define). Eles **apagam e recriam as tabelas**
do banco apontado:

```bash
docker compose up -d db
TEST_DATABASE_URL=postgresql+psycopg://erp:erp@localhost:5432/erp pytest -q      # 21 testes
```

## Limites conhecidos

- Se um worker for morto no meio de uma tarefa, ela fica em `running` e não volta sozinha para a fila.
- Uma nova tentativa repete a instrução inteira. Reservar e cancelar de novo são recusados pelo ERP, mas "avançar o
  pedido" pode andar duas etapas se a falha vier depois da primeira escrita.
- As tabelas são criadas na subida da API, sem migrações.
- A qualidade das respostas depende do modelo; os testes usam um modelo roteirizado e a medida com um LLM de
  verdade é a da pasta `evals/`.
