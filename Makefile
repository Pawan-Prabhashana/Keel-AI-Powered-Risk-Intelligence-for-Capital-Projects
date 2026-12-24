.PHONY: up down install dev-api dev-web test train demo-reset

up:            ## Build and start everything at http://localhost:3000
	docker compose up --build --detach --wait

down:          ## Stop the containers, keeping the data
	docker compose down

install:       ## Set up local development
	python3.12 -m venv backend/.venv
	backend/.venv/bin/pip install -r backend/requirements.txt -r backend/requirements-dev.txt
	cd frontend && npm ci

dev-api:       ## API with reload on port 8000
	cd backend && .venv/bin/uvicorn api.app:create_app --factory --reload

dev-web:       ## Console with reload on port 3000
	cd frontend && npm run dev

test:          ## Everything CI runs, except the containers
	cd backend && .venv/bin/ruff check . && .venv/bin/pytest
	cd frontend && npm run lint && npm run typecheck && npm test && npm run build

train:         ## Retrain the delay model and rewrite its metrics
	cd backend && .venv/bin/python -m ml.train

demo-reset:    ## Rebuild the demo so its dates are current again
	cd backend && .venv/bin/python -m demo.seed --reset
