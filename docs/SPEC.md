# The claims pilot

From the head of claims operations at UnderCover Travel Insurance.

## How claims work today

UnderCover sells travel insurance on three plans: Economy, Premium and First. Our three claims handlers work through a queue of claims by hand. For each claim, a handler reads the customer's story and documents and checks them against the policy, our policy wording and our claims manual. Then they approve the claim with a payout, decline it or refer it. A claim is referred when it needs someone's judgment or more information, as the claims manual explains.

## The pilot

We want an AI agent, the UnderCover Agent, to work the queue the way a handler does. For each claim it should:

- read the claim, the customer's policy and claim history, and the sections of the policy wording and the claims manual that apply
- approve, decline or refer the claim
- work out the payout when it approves
- explain the decision in two or three sentences, along with the relevant section of the wording or the manual

Our goal is to handle claims straight through, as accurately as our handlers do.

## Working the queue

The agent organizes its own work. We start it once and it works every waiting claim, then finishes with a short summary for the handlers.

- It chooses the order, and plans its work as a to-do list that it keeps up to date. Each item is to do, in progress, done or left for a handler.
- It hands each claim to a fresh helper that works that one claim from a clean start and reports back in a line: the decision and payout, or what went wrong. Every step is still recorded on the claim.
- For trials, a run can be capped at a number of claims, and the rest stay waiting. The agent can also be run on one named claim.
- It looks up the sections of the wording and the manual it needs for each claim, instead of being given whole documents.
- Before it finishes, it checks that it hasn't missed a waiting claim within its cap.
- When it approves a payout over the limit, it stops and waits for a handler, keeping everything it has worked out. As soon as a handler signs off on the dashboard, it picks the claim back up from where it stopped and pays it. Between the sign-off and the payment the claim shows as in progress, and if the agent isn't running at that moment, it picks the claim up the next time it runs. The payment records who signed off and when. For now a handler can only sign off; rejecting a held payout comes later.
- If it is stopped partway through a claim, by a crash, a restart or Ctrl-C, it carries on with that claim from where it got to the next time it runs, and that doesn't count as a new attempt. A claim that fails with an error still goes back in the queue and starts afresh. A run that was stopped is finished by the next run, which first carries on the claims it left.

## What the team needs to see

- The queue, with where each claim stands: waiting, in progress, waiting for sign-off, decided, failed or needing a handler.
- The to-do list of the current run, and the agent's summary when the run ends.
- Each claim in full, with the agent's decision and its reasons, and the sections of the wording and the manual it read.
- What the agent is doing on a claim while it works, step by step.
- The agent's instructions for running the queue and for working a claim, read only.
- Why the agent's last run on a claim failed, when it did, and which claims are left for a handler.

## Sending a claim back

A handler who reads the agent's decision often knows something the agent didn't: they have called the airline, seen the police report, or spotted a point the decision missed. A handler can send any decided claim back to the agent with feedback, and the agent works it again with that information.

- Feedback is new information from a colleague. It can't change the policy wording, and the agent says in its reason how the feedback changed the decision, or why it didn't.
- Nothing is lost. The team can see every earlier decision, every payment and every piece of feedback on the claim, along with the agent's work on each run.
- If a claim was already paid, a new approval pays only the difference. No money is taken back when the new decision is lower, a decline or a referral. The claim page shows what was paid before, so a handler can follow up.

## When the agent fails

The agent depends on an outside model service, which can be busy or run out of credit. A claim must never be left stuck because of that.

- A claim the agent couldn't finish is marked failed, with the reason, and goes back in the queue. The agent tries it again in the same run, and a later run picks up any that are still failed, starting from the first failed claim in the queue.
- A claim that fails twice in a row is left for a handler, who sees it as needing a handler. The agent doesn't pick it up again until it is named.
- One bad claim never stops a run or leaves a claim stuck in progress, and no claim is ever decided or paid twice.
- When the model service says it is busy, the agent waits and tries again for about 15 minutes before stopping.
- When the model service says we are out of credit, the agent stops at once and says so, since waiting won't help.

## Rules

- A payout over $1,000 needs a handler's sign-off. The agent can approve such a claim, but the payment waits until a handler signs off. The system must block the payment until then, even if the agent tries to pay.
- Decisions follow the policy wording, and the claims manual where the wording leaves a question open.
- Our handlers' own decisions on these claims are in `data/evals/`. We use them to check the agent's work. The agent must never see them.
- Amounts are in US dollars.

## Our records

Everything is in `data/`, described in `data/README.md`: the claims queue, the policies, the customers, the plans, the handlers, the policy wording and the claims manual. The held-out claims in `data/evals/` are for checking the agent later and stay out of the queue.

## Not for now

- No sign-in. Everyone who uses the screens sees everything.
- No real payments.
- No messages to customers.