import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "./App";
import type { Claim, Decision, Handler, Step } from "./api";
import { Refusal, claim, history, policy, stubApi } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const handlers: Handler[] = [
  {
    handler_id: "HND-03",
    name: "Priya Raman",
    role: "Claims Handler",
    can_approve_over_limit: false,
  },
];

const referral: Decision = {
  decision: "refer",
  payout: 0,
  section: "Section 5, Baggage and Personal Effects",
  reason: "The police report is missing.",
  decided_at: "2026-12-04T10:00:00+00:00",
  signed_off_by: null,
  signed_off_at: null,
};

const referred: Claim = {
  ...claim,
  status: "decided",
  thread_id: "t-1",
  decision: referral,
};

const feedback = {
  handler_id: "HND-03",
  handler_name: "Priya Raman",
  text: "I have checked the police report.",
  created_at: "2026-12-04T11:00:00+00:00",
};

const sentBack: Claim = {
  ...claim,
  sent_back: true,
  thread_id: "t-1",
  earlier_decisions: [{ ...referral, payment: null }],
  feedback: [feedback],
};

function step(stepId: number, threadId: string, content: string): Step {
  return {
    step_id: stepId,
    thread_id: threadId,
    kind: "message",
    content,
    created_at: "2026-12-04T10:00:00+00:00",
  };
}

function showClaim(shown: Claim, steps: Step[] = []) {
  const routes: Record<string, unknown> = {
    "GET /api/claims/CLM-1002": shown,
    "GET /api/claims/CLM-1002/steps": steps,
    "GET /api/policies/POL-2002": policy,
    "GET /api/customers/CUS-3002/claims": history,
    "GET /api/handlers": handlers,
  };
  const fetchMock = stubApi(routes);
  render(
    <MemoryRouter initialEntries={["/claims/CLM-1002"]}>
      <App />
    </MemoryRouter>,
  );
  return { routes, fetchMock };
}

async function panel(name: string) {
  const heading = await screen.findByRole("heading", { name });
  const section = heading.closest("section");
  if (!section) throw new Error(`${name} has no panel`);
  return within(section);
}

async function fillIn(form: Awaited<ReturnType<typeof panel>>, text: string) {
  const select = form.getByRole("combobox", { name: "Handler" });
  await within(select).findByText("Priya Raman");
  fireEvent.change(select, { target: { value: "HND-03" } });
  fireEvent.change(form.getByRole("textbox", { name: "Feedback" }), {
    target: { value: text },
  });
}

it("sends a decided claim back to the agent with feedback", async () => {
  const { routes, fetchMock } = showClaim(referred);
  const form = await panel("Send back to the agent");
  const button = form.getByRole("button", { name: "Send back to the agent" });
  expect(button).toHaveProperty("disabled", true);

  await fillIn(form, "  I have checked the police report.  ");
  routes["POST /api/claims/CLM-1002/rerun"] = sentBack;
  routes["GET /api/claims/CLM-1002"] = sentBack;
  fireEvent.click(button);

  const decision = await panel("Decision");
  expect(await decision.findByText(/Sent back to the agent/)).toBeDefined();
  const heading = document.querySelector(".claim-heading");
  expect(heading?.textContent).toContain("WaitingSent back");
  expect(
    screen.queryByRole("heading", { name: "Send back to the agent" }),
  ).toBeNull();
  const [, init] = fetchMock.mock.calls.find(
    ([path, request]) =>
      path === "/api/claims/CLM-1002/rerun" && request?.method === "POST",
  ) ?? [undefined, undefined];
  expect(init?.body).toBe(
    JSON.stringify({
      handler_id: "HND-03",
      feedback: "I have checked the police report.",
    }),
  );
});

it("needs feedback before sending", async () => {
  showClaim(referred);
  const form = await panel("Send back to the agent");
  await fillIn(form, "   ");
  expect(
    form.getByRole("button", { name: "Send back to the agent" }),
  ).toHaveProperty("disabled", true);
});

it("shows why sending back was refused", async () => {
  const { routes } = showClaim(referred);
  const form = await panel("Send back to the agent");
  await fillIn(form, "Please look again.");
  routes["POST /api/claims/CLM-1002/rerun"] = new Refusal(
    409,
    "Claim CLM-1002 has not been decided",
  );
  fireEvent.click(form.getByRole("button", { name: "Send back to the agent" }));
  expect((await form.findByRole("alert")).textContent).toBe(
    "Claim CLM-1002 has not been decided",
  );
});

it("offers no send-back on a claim that is waiting", async () => {
  showClaim(claim);
  await panel("Decision");
  expect(
    screen.queryByRole("heading", { name: "Send back to the agent" }),
  ).toBeNull();
  expect(
    screen.queryByRole("heading", { name: "Earlier decisions and feedback" }),
  ).toBeNull();
});

it("shows earlier decisions and feedback in time order", async () => {
  showClaim({
    ...sentBack,
    earlier_decisions: [
      {
        ...referral,
        decision: "approve",
        payout: 420,
        payment: {
          amount: 420,
          paid_at: referral.decided_at,
          signed_off_by: null,
          signed_off_at: null,
        },
      },
    ],
  });
  const history = await panel("Earlier decisions and feedback");
  const items = history.getAllByRole("listitem");
  expect(items).toHaveLength(2);
  expect(within(items[0]).getByText("Approved")).toBeDefined();
  expect(within(items[0]).getByText(/^Paid/).textContent).toBe("Paid $420.00");
  expect(within(items[1]).getByText("Feedback from Priya Raman")).toBeDefined();
  expect(within(items[1]).getByText(feedback.text)).toBeDefined();
});

it("groups the steps by run, newest first", async () => {
  showClaim(sentBack, [
    step(1, "t-1", "First look."),
    step(2, "t-2", "Second look."),
  ]);
  const steps = await panel("Agent at work");
  const runs = await steps.findAllByRole("heading", { level: 3 });
  expect(runs.map((run) => run.textContent)).toEqual(["Run 2", "Run 1"]);
  expect(steps.getByText("Second look.")).toBeDefined();
});

it("shows no run headings for a single run", async () => {
  showClaim(referred, [step(1, "t-1", "Only look.")]);
  const steps = await panel("Agent at work");
  expect(await steps.findByText("Only look.")).toBeDefined();
  expect(steps.queryByRole("heading", { level: 3 })).toBeNull();
});

it("shows what was paid under an earlier decision", async () => {
  showClaim({
    ...referred,
    decision: { ...referral, decision: "decline" },
    amount_paid: 420,
  });
  const decision = await panel("Decision");
  expect(decision.getByText(/under an earlier decision/).textContent).toBe(
    "Paid $420.00 under an earlier decision",
  );
});

it("shows a top-up alongside the earlier payment", async () => {
  showClaim({
    ...referred,
    decision: { ...referral, decision: "approve", payout: 500 },
    payment: {
      amount: 80,
      paid_at: referral.decided_at,
      signed_off_by: null,
      signed_off_at: null,
    },
    amount_paid: 500,
  });
  const decision = await panel("Decision");
  const paid = decision.getAllByText(/^Paid/).map((line) => line.textContent);
  expect(paid).toEqual([
    "Paid $80.00",
    "Paid $420.00 under an earlier decision",
  ]);
  expect(decision.queryByText("Not paid yet")).toBeNull();
});

it("doesn't say not paid when an earlier payment covers the payout", async () => {
  showClaim({
    ...referred,
    decision: { ...referral, decision: "approve", payout: 420 },
    amount_paid: 420,
  });
  const decision = await panel("Decision");
  expect(decision.queryByText("Not paid yet")).toBeNull();
});
