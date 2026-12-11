FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir .
COPY evals ./evals
ENV PYTHONUNBUFFERED=1
CMD ["uvicorn", "erp_agent.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
