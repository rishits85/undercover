# The claims pilot

From the head of claims operations at UnderCover Travel Insurance.

## How claims work today

UnderCover sells travel insurance on three plans: Economy, Premium and First. Our three claims handlers work through a queue of claims by hand. For each claim, a handler reads the customer's story and documents and checks them against the policy and our policy wording. Then they approve the claim with a payout, decline it or refer it. A claim is referred when it needs someone's judgment or more information, as the claims manual explains.

## The pilot

We want an AI agent, the UnderCover Agent, to work the queue the way a handler does. For each claim it should:

- read the claim, the customer's policy and claim history, and the policy wording
- approve, decline or refer the claim
- work out the payout when it approves
- explain the decision in two or three sentences, along with the relevant section of the policy

Our goal is to handle claims straight through, as accurately as our handlers do.

## What the team needs to see

- The queue, with where each claim stands: waiting, in progress, waiting for sign-off, decided or failed.
- Each claim in full, with the agent's decision and its reasons.
- What the agent is doing on a claim while it works, step by step.
- The agent's instructions, read only.
- Why the agent's last run on a claim failed, when it did.

## Sending a claim back

A handler who reads the agent's decision often knows something the agent didn't: they have called the airline, seen the police report, or spotted a point the decision missed. A handler can send any decided claim back to the agent with feedback, and the agent works it again with that information.

- Feedback is new information from a colleague. It can't change the policy wording, and the agent says in its reason how the feedback changed the decision, or why it didn't.
- Nothing is lost. The team can see every earlier decision, every payment and every piece of feedback on the claim, along with the agent's work on each run.
- If a claim was already paid, a new approval pays only the difference. No money is taken back when the new decision is lower, a decline or a referral. The claim page shows what was paid before, so a handler can follow up.

## When the agent fails

The agent depends on an outside model service, which can be busy or run out of credit. A claim must never be left stuck because of that.

- A claim the agent couldn't finish is marked failed, with the reason, and the next run of the agent picks it up again, starting from the first failed claim in the queue.
- When the model service says it is busy, the agent waits and tries again for about 15 minutes before stopping.
- When the model service says we are out of credit, the agent stops at once and says so, since waiting won't help.

## Rules

- A payout over $1,000 needs a handler's sign-off. The agent can approve such a claim, but the payment waits until a handler signs off. The system must block the payment until then, even if the agent tries to pay.
- Decisions follow the policy wording.
- Our handlers' own decisions on these claims are in `data/evals/`. We use them to check the agent's work. The agent must never see them.
- Amounts are in US dollars.

## Our records

Everything is in `data/`, described in `data/README.md`: the claims queue, the policies, the customers, the plans, the handlers, the policy wording and the claims manual. The held-out claims in `data/evals/` are for checking the agent later and stay out of the queue.

## Not for now

- The claims manual. For the pilot, the agent works from the policy wording alone.
- No sign-in. Everyone who uses the screens sees everything.
- No real payments.
- No messages to customers.