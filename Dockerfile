FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 HEADLESS=1 DASH_HOST=0.0.0.0 TRUST_PROXY=1
WORKDIR /app
COPY requirements-cloud.txt .
RUN pip install --no-cache-dir -r requirements-cloud.txt
COPY app app
COPY dashboard dashboard
COPY db db
COPY tests tests
RUN useradd -m gold && chown -R gold /app
USER gold
EXPOSE 8000
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/login',timeout=4)" || exit 1
CMD ["python", "-m", "app.main"]
