# One-command entry points. First run creates .venv and installs pinned dependencies.
VENV := .venv
PY   := $(VENV)/bin/python

.PHONY: run run-split test scenario scenario-live integrity evals deploy teardown deploy-agentcore teardown-agentcore clean

$(VENV)/.installed: requirements.txt requirements-dev.txt
	python3 -m venv $(VENV)
	$(VENV)/bin/pip install -q -r requirements-dev.txt
	touch $@

run: $(VENV)/.installed          ## start the chat + ops panel on http://localhost:8000
	$(VENV)/bin/uvicorn setuhaul.api:app --port 8000

run-split: $(VENV)/.installed    ## same app, but the agent loop runs in its AgentCore container (Docker)
	./scripts/run_split.sh

test: $(VENV)/.installed         ## all tests, no AWS needed
	$(PY) -m pytest -q

scenario: $(VENV)/.installed     ## scenario run, scripted agent -> docs/scenario_run.md
	$(PY) -m scripts.scenario_run

scenario-live: $(VENV)/.installed ## scenario run on Bedrock -> docs/scenario_run_live.md
	$(PY) -m scripts.scenario_run --live

integrity: $(VENV)/.installed    ## integrity proof -> docs/integrity_result.md
	$(PY) -m scripts.integrity_proof

evals: $(VENV)/.installed        ## eval suite on Bedrock, 3 repeats
	$(PY) -m evals.run --repeat 3

deploy:                          ## build, push and run on AWS ECS Express Mode; prints the URL
	./deploy/deploy.sh

teardown:                        ## delete the AWS demo (service, load balancer, image, secrets)
	./deploy/teardown.sh

deploy-agentcore:                ## move the agent loop to AWS Bedrock AgentCore (after make deploy)
	./deploy/deploy-agentcore.sh

teardown-agentcore:              ## delete the AgentCore runtime; ECS runs the agent itself again
	./deploy/teardown-agentcore.sh

clean:
	rm -rf $(VENV) var
