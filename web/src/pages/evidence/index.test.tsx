import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import EvidencePage from "./index";
import { mockFetch, renderPage, type Handler } from "../workspace/test-utils";
import project from "./__fixtures__/project.json";
import evidenceEnv from "./__fixtures__/evidence_envelope.json";
import diagnoseEnv from "./__fixtures__/diagnose_envelope.json";
import samples from "./__fixtures__/samples.json";
import preview from "./__fixtures__/preview.json";
import verify from "./__fixtures__/verify.json";
import meta from "../workspace/__fixtures__/meta.json";

afterEach(() => vi.unstubAllGlobals());

const card = { diagnose: diagnoseEnv, evidence: evidenceEnv };
const openapiWithVerify = { paths: { "/api/verify_certificate": { post: {} } } };

function routes(extra: Record<string, Handler> = {}): Record<string, Handler> {
  return {
    "/api/meta": { body: meta },
    "/api/project": { body: project },
    "/api/card": { body: card },
    "/api/evidence/samples": { body: samples },
    "/api/openapi.json": { body: openapiWithVerify },
    ...extra,
  };
}

const pct = (p: number) => `${(p * 100).toFixed(1)}%`;

describe("Evidence Explorer", () => {
  it("highlights the quoted spans of a document at their offsets, and every quote is exact", async () => {
    mockFetch(routes());
    renderPage(<EvidencePage />, { route: "/evidence" });
    const text = await screen.findByTestId("document-text");
    const doc = project.documents[0];
    const fact = project.facts.find((f) => f.source.doc_id === doc.doc_id)!;
    const marks = [...text.querySelectorAll("mark[data-span]")];
    expect(marks.some((m) => m.getAttribute("data-span") === `${fact.source.start}-${fact.source.end}`)).toBe(true);
    expect(text.textContent).toBe(doc.text);
    expect(screen.queryByText(/quote mismatch/)).toBeNull();
    expect(screen.getAllByText("quote exact").length).toBeGreaterThan(0);
  });

  it("a claim's quote opens its document with the span focused", async () => {
    mockFetch(routes());
    const user = userEvent.setup();
    renderPage(<EvidencePage />, { route: "/evidence" });
    await user.click(await screen.findByRole("tab", { name: "Claims & facts" }));
    const claim = evidenceEnv.result.claims[0];
    const row = (await screen.findAllByTestId("claim-row"))[0];
    await user.click(within(row).getByTitle(`Open ${claim.source.doc_id} at this quote`));
    const text = await screen.findByTestId("document-text");
    const focused = text.querySelector("mark[data-focus]");
    expect(focused).not.toBeNull();
    expect(claim.source.quote).toContain(focused!.textContent);
  });

  it("shows both readings of an ambiguous value with their probabilities", async () => {
    mockFetch(routes());
    const user = userEvent.setup();
    renderPage(<EvidencePage />, { route: "/evidence" });
    await user.click(await screen.findByRole("tab", { name: "Ambiguity & conflicts" }));
    const amb = await screen.findAllByTestId("ambiguity");
    expect(amb).toHaveLength(evidenceEnv.result.ambiguous.length);
    const readings = within(amb[0]).getAllByTestId("reading");
    const expected = evidenceEnv.result.ambiguous[0].readings;
    expect(readings).toHaveLength(expected.length);
    expected.forEach((r, i) => {
      expect(readings[i]).toHaveTextContent(pct(r.probability));
      expect(readings[i]).toHaveTextContent(r.note);
    });
    expect(screen.getByText("No conflicting claims")).toBeInTheDocument();
  });

  it("lists binding chains with their source quotes", async () => {
    mockFetch(routes());
    const user = userEvent.setup();
    renderPage(<EvidencePage />, { route: "/evidence" });
    await user.click(await screen.findByRole("tab", { name: "Binding chains" }));
    const links = await screen.findAllByTestId("chain-link");
    expect(links).toHaveLength(diagnoseEnv.result.milestones.reduce((n, m) => n + m.binding_chain.length, 0));
    const first = diagnoseEnv.result.milestones[0].binding_chain[0];
    expect(links[0]).toHaveTextContent(first.description);
    expect(links[0]).toHaveTextContent(first.sources[0].quote);
  });

  it("independently verifies a certificate: sends exactly {certificate}, shows verdict, checker and state hash", async () => {
    const { calls } = mockFetch(routes({ "POST /api/verify_certificate": { body: verify } }));
    const user = userEvent.setup();
    renderPage(<EvidencePage />, { route: "/evidence" });
    await user.click(await screen.findByRole("tab", { name: "Certificates" }));
    const cert = (await screen.findAllByTestId("certificate"))[0];
    const btn = within(cert).getByRole("button", { name: /Independently verify/ });
    await waitFor(() => expect(btn).toBeEnabled());
    await user.click(btn);
    const res = await within(cert).findByTestId("verify-result");
    expect(res).toHaveTextContent("verified");
    expect(res).toHaveTextContent(verify.checked_by);
    expect(within(res).getByTitle(verify.state_sha256)).toBeInTheDocument();
    const body = calls.find((c) => c.method === "POST")!.body;
    expect(body).toEqual({ certificate: diagnoseEnv.result.milestones[0].certificate });
  });

  it("shows a failed verdict's detail verbatim", async () => {
    const detail = "cycle total is not negative: the certificate does not prove infeasibility";
    mockFetch(routes({ "POST /api/verify_certificate": { body: { ...verify, passed: false, detail } } }));
    const user = userEvent.setup();
    renderPage(<EvidencePage />, { route: "/evidence" });
    await user.click(await screen.findByRole("tab", { name: "Certificates" }));
    const cert = (await screen.findAllByTestId("certificate"))[0];
    const btn = within(cert).getByRole("button", { name: /Independently verify/ });
    await waitFor(() => expect(btn).toBeEnabled());
    await user.click(btn);
    const res = await within(cert).findByTestId("verify-result");
    expect(res).toHaveTextContent("verification failed");
    expect(within(res).getByText(detail)).toBeInTheDocument();
  });

  it("without the verify endpoint: the button is disabled with the reason and recorded verdicts are shown", async () => {
    mockFetch(routes({ "/api/openapi.json": { body: { paths: {} } } }));
    const user = userEvent.setup();
    renderPage(<EvidencePage />, { route: "/evidence" });
    await user.click(await screen.findByRole("tab", { name: "Certificates" }));
    const cert = (await screen.findAllByTestId("certificate"))[0];
    expect(await within(cert).findByTestId("verify-disabled-reason")).toHaveTextContent(/not available here/);
    expect(within(cert).getByRole("button", { name: /Independently verify/ })).toBeDisabled();
    const ms = diagnoseEnv.result.milestones[0];
    const recorded = diagnoseEnv.checks.find((c) => c.check === `certificate:${ms.certificate.kind}:${ms.milestone_id}`)!;
    expect(within(cert).getByText(recorded.detail)).toBeInTheDocument();
  });

  it("previews a prepared SYNTHETIC document and shows which analyzer outputs change", async () => {
    const { calls } = mockFetch(routes({ "POST /api/evidence/preview": { body: preview } }));
    const user = userEvent.setup();
    renderPage(<EvidencePage />, { route: "/evidence" });
    await user.click(await screen.findByRole("tab", { name: "Preview a document" }));
    expect(await screen.findByTestId("sample")).toHaveTextContent(samples.samples[0].label);
    await user.click(screen.getByRole("button", { name: /Preview evidence/ }));
    const res = await screen.findByTestId("preview-result");
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ document: samples.samples[0].document });
    for (const a of preview.changed_analyzers) expect(within(res).getAllByText(new RegExp(`^${a}`)).length).toBeGreaterThan(0);
    expect(within(res).getAllByTestId("claim-row")).toHaveLength(preview.claims.length);
  });

  it("empty and error states stay honest", async () => {
    mockFetch(
      routes({ "/api/project": { body: { ...project, documents: [] } }, "/api/card": { status: 500, body: { detail: "engine failed" } } }),
    );
    renderPage(<EvidencePage />, { route: "/evidence" });
    expect(await screen.findByText("No documents")).toBeInTheDocument();
    expect((await screen.findAllByRole("alert"))[0]).toHaveTextContent("HTTP 500");
  });
});
