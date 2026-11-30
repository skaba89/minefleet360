FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
RUN useradd --create-home --uid 10002 leads && mkdir /data && chown leads:leads /data && chmod 700 /data
COPY requirements.txt ./
RUN pip install -r requirements.txt
COPY leads.py cli.py ./
USER leads
VOLUME /data
EXPOSE 8090
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8090/healthz', timeout=2)"
# Un seul processus : la limitation de débit est en mémoire. Journal d'accès désactivé (adresses IP).
CMD ["uvicorn", "leads:app", "--factory", "--host", "0.0.0.0", "--port", "8090", "--no-access-log", "--no-proxy-headers"]
