# Rules for every agent working in this repo

- Read TONIGHT_Phase_A.md, DEMO_SPEC.md, cpath/schemas.py, cpath/registry.py, OWNERSHIP.md first.
- Edit ONLY the files OWNERSHIP.md gives your worker id. Never edit cpath/schemas.py, cpath/registry.py, cpath/project.py, cpath/llm.py.
- If the contract seems wrong, append the request to STATUS.md and work around it; do not change it.
- Every model call goes through cpath/llm.py. Never invent numbers, quotes or model outputs.
- Python: C:/dev/cp-venv/Scripts/python.exe. Gate: `python check.py` must be GREEN.
- Done = check green, one line in STATUS.md, stop. Do NOT git commit (H1 commits).
