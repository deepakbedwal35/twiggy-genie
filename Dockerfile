FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.9.18 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
ENV PATH="/app/.venv/bin:$PATH" DB=/state/twiggy.db
COPY seed.py .
RUN python seed.py && useradd -u 10001 -m genie && mkdir /state && chown genie /state
COPY main.py agent.py intents.py matching.py commerce.py index.html ./
USER genie
EXPOSE 8000
CMD ["uvicorn","main:app","--host","0.0.0.0","--port","8000"]
