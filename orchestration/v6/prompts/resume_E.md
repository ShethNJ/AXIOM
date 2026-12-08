Worker E remaining work: the mission API and MCP tools now run against the REAL conductor (no fake). Add an
end-to-end API test: create mission (demo project, objective "Recover Hall 2 energization by day 95 at minimum
expected cost; delay costs $50,000 per day; budget $80,000."), run, approve through the human session only, run
until done; certificates verify with `cpath/v6/certs.py`; an MCP client cannot approve or clarify; a document event
cannot grant approval. Finish the full gate and update `orchestration/v6/handoffs/E.md` (it exists; correct it).
