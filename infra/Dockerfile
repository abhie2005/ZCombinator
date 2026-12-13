FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# Playwright's Node driver (CDP into the Notte session) needs libatomic
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends libatomic1 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY pyproject.toml README.md ./
COPY continuum ./continuum
COPY verticals ./verticals
RUN pip install --no-cache-dir --no-deps .
ENV CONTINUUM_DATA_DIR=/var/lib/continuum CONTINUUM_BROWSER=notte
EXPOSE 8000
CMD ["uvicorn","continuum.main:app","--host","0.0.0.0","--port","8000","--proxy-headers","--forwarded-allow-ips","*"]
