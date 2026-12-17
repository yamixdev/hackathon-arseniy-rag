"""Keep local credentials and provider choices out of the test suite."""

import os

for key in ("LLM_API_KEY", "LLM_MODEL", "LLM_BASE_URL"):
    os.environ[key] = ""
os.environ.update(LLM_MODE="mock", TOP_K="8", ABSTAIN_THRESHOLD="0.5", LLM_MAX_RETRIES="1")
