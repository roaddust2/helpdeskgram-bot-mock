install:
	python3 -m pip install -r requirements-dev.txt

lint:
	python3 -m flake8

test:
	python3 -m pytest

test-coverage:
	python3 -m coverage run -m pytest tests
	python3 -m coverage report --omit=*/tests/*
	python3 -m coverage xml --omit=*/tests/*

start:
	python3 app.py

docker:
	docker build -t helpdeskgram-bot-mock .
