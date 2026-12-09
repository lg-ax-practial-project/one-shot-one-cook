FROM python:3.12-slim
WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/srv
COPY requirements.txt requirements-agent.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-agent.txt && useradd --create-home cook && mkdir -p /data && chown cook /data
COPY app app
COPY tests tests
COPY agent agent
USER cook
CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8080"]
