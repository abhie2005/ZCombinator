FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY pyproject.toml README.md ./
COPY continuum ./continuum
COPY verticals ./verticals
RUN pip install --no-cache-dir --no-deps .
ENV CONTINUUM_DATA_DIR=/var/lib/continuum CONTINUUM_BROWSER=notte
EXPOSE 8000
CMD ["uvicorn","continuum.main:app","--host","0.0.0.0","--port","8000","--proxy-headers","--forwarded-allow-ips","*"]
