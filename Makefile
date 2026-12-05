.PHONY: setup validate test eval gates develop build publish
setup:
	python3 -m pip install -r requirements.txt
validate:
	python3 -m pytest validation/ -q
test:
	python3 -m pytest modules -q
# Rubric eval with Claude (needs ANTHROPIC_API_KEY; about $0.10-0.15 per module).
#   make eval MODULE=modules/cnit381-w2-docker      one module
#   make eval                                       every module
#   make eval MODULE=modules/... DRY=1              build the prompt only, no API call
eval:
	python3 -m orchestrator.rubric_eval $(if $(MODULE),$(MODULE),--all) $(if $(DRY),--dry-run,)
# All quality gates for one module (or every module): schema+structure, lab tests, rubric eval.
#   make gates MODULE=modules/cnit381-w2-docker
#   make gates NO_RUBRIC=1                          free gates only, every module
gates:
	python3 -m orchestrator.orchestrator gates $(if $(MODULE),$(MODULE),--all) $(if $(NO_RUBRIC),--no-rubric,)
# Revise one module with the Claude Code subagents (headless `claude -p`, your Claude Code
# login) until the gates pass, at most MAX_REVISIONS times; commits on a new branch.
#   make develop MODULE=modules/cnit381-w12-ai-agent TASK="Change SW1 to .4" NO_RUBRIC=1
develop:
	python3 -m orchestrator.orchestrator develop $(MODULE) $(if $(TASK),--task "$(TASK)",) $(if $(NO_RUBRIC),--no-rubric,)
# Word handouts from content.md into build/docx/ (build/ is gitignored).
#   make build MODULE=modules/cnit381-w2-docker      one module
#   make build                                      every module
build:
	python3 -m compiler.build_docx $(if $(MODULE),$(MODULE),--all)
# Show which approved module versions would become GitHub Releases. Releases themselves
# are created only by CI on main, after a reviewer approves the `publish` environment.
publish:
	python3 -m compiler.publish plan
