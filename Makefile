.PHONY: setup dev server web check interview

setup: ## install everything
	uv sync
	npm --prefix web install

dev: ## start the server (8000) and the web app (5173)
	$(MAKE) -j2 server web

server:
	uv run uvicorn server.main:app --reload --reload-dir server --port 8000 --timeout-graceful-shutdown 3

web:
	npm --prefix web run dev

check: ## run the tests and check the types
	uv run pytest -q
	npm --prefix web run build

interview: ## the voice agent for the video interview
	uv run python interview/agent.py dev
