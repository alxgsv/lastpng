PYTHON ?= python3
WORKERS ?= 4
WEIGHTS ?= ../models/higher.f32le

.PHONY: reproduce validate

reproduce:
	$(PYTHON) teacher/build.py --workers $(WORKERS)
	$(PYTHON) prepare.py
	$(PYTHON) train.py
	cmp work/higher.f32le ../models/higher.f32le
	$(PYTHON) validate.py --expect-reference work/higher.f32le
	$(PYTHON) validate.py --expect-reference --split test work/higher.f32le

validate:
	$(PYTHON) validate.py $(WEIGHTS)
	$(PYTHON) validate.py --split test $(WEIGHTS)
