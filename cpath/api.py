"""Local HTTP API for the web UI and judge mode (FastAPI). Binds 127.0.0.1 only.

    python -m cpath.api [--port 8765]

Read endpoints never return the human token. The single write endpoint that grants an approval,
POST /jobs/{job_store}/approve, requires header `X-Human-Token` equal to the local token in var/human_token
(cpath.runtime.human): it is the web UI's human channel. The MCP server has no equivalent.
"""
from __future__ import annotations

import argparse
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from cpath.runtime import human, service

HOST = "127.0.0.1"


class ApproveBody(BaseModel):
    plan_hash: str
    approved_by: str
    action_id: str = "*"


def _job_call(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except service.ServiceError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


def create_app() -> FastAPI:
    app = FastAPI(title="CriticalPath local API", version="0.2.0",
                  description="Local only (127.0.0.1). Approvals require the local human token.")

    @app.get("/jobs/{job_store}")
    def job_status(job_store: str) -> dict:
        return _job_call(service.job_status, job_store)

    @app.get("/jobs/{job_store}/pending")
    def job_pending(job_store: str) -> dict:
        return _job_call(service.pending_approval, job_store)

    @app.post("/jobs/{job_store}/approve")
    def approve(job_store: str, body: ApproveBody, x_human_token: Optional[str] = Header(default=None)) -> dict:
        if not x_human_token:
            raise HTTPException(status_code=401, detail="missing X-Human-Token: approvals come from a human only")
        if not human.check_token(x_human_token):
            raise HTTPException(status_code=403, detail="wrong human token")
        out = _job_call(human.grant_approval, job_store, body.plan_hash, body.approved_by, "api",
                        action_id=body.action_id)
        if not out["approved"]:
            raise HTTPException(status_code=409, detail=out)
        return out

    return app


def main(argv: Optional[list[str]] = None) -> int:
    import uvicorn

    ap = argparse.ArgumentParser(prog="python -m cpath.api")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args(argv)
    human.ensure_token()
    print(f"CriticalPath API on http://{HOST}:{args.port} (local only). Human token file: {human.token_path()}")
    uvicorn.run(create_app(), host=HOST, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
