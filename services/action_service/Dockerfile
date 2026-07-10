FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY services/action_service/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY services/action_service/app /app/app
COPY case /app/case
COPY services/action_service/docker-entrypoint.sh /usr/local/bin/action-service-entrypoint
RUN chmod +x /usr/local/bin/action-service-entrypoint

EXPOSE 8000

ENTRYPOINT ["/usr/local/bin/action-service-entrypoint"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
