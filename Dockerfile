FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 TZ=Africa/Cairo
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 8000
# One worker on purpose: sessions and the double-booking lock live in this process.
CMD ["uvicorn", "webhook:app_from_env", "--factory", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
