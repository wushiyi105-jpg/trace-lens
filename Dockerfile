FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TRACE_LENS_DATA_DIR=/data

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY trace_lens ./trace_lens
RUN pip install --no-cache-dir .

RUN mkdir -p /data
EXPOSE 8043
CMD ["uvicorn", "trace_lens.iface.web:create_app", "--factory", "--host", "0.0.0.0", "--port", "8043"]
