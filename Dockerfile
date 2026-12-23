FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && apt-get clean
WORKDIR /app
COPY requirements.txt .
RUN --mount=type=secret,id=build_ca,target=/etc/ssl/certs/ca-certificates.crt python -m pip install --no-cache-dir -r requirements.txt
COPY --chown=10001:10001 stocklens/ ./stocklens/
USER 10001:10001
EXPOSE 8866
CMD ["python", "-m", "uvicorn", "stocklens.api:app", "--host", "0.0.0.0", "--port", "8866"]
