# Run from the repo root: make -f infra/Makefile <target>
SHELL := /bin/bash
IMAGE ?= $(shell grep -E '^CONTINUUM_IMAGE=' .env | cut -d= -f2)

requirements.txt: uv.lock
	uv export --no-dev --frozen --no-hashes --no-emit-project -o requirements.txt >/dev/null

dev:
	uv run uvicorn continuum.main:app --reload --port 8000

test:
	uv run pytest -q -m "not network"

tunnel:  ## public URL for the Notte cloud browser while developing locally (Pinggy, no account)
	ssh -p 443 -o StrictHostKeyChecking=accept-new -o ServerAliveInterval=30 -R0:localhost:8000 a.pinggy.io

image: requirements.txt  ## needs Docker Desktop running + `gh auth refresh -s write:packages`
	docker buildx build --platform linux/amd64 -f infra/Dockerfile -t $(IMAGE) --push .

smol:  ## deploy to Smol Cloud without Docker (base image + upload + pip install)
	uv run python infra/smol_up.py --mode bootstrap

smol-image:
	uv run python infra/smol_up.py --mode image

smol-down:
	uv run python infra/smol_up.py --down
