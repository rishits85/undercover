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

A handler starts a dispatch from the queue page, choosing how many claim agents work at once, from 1 to 25. The dispatch works every claim left in progress and every waiting claim, oldest submitted first, and finishes with a summary for the handlers built from our records.

- Code chooses the claims and keeps track of the dispatch, with no model, since choosing the next claim is a fixed rule. Only one dispatch or evaluation runs at a time.
- Each claim is worked by a fresh claim agent that works that one claim from a clean start. Every step is still recorded on the claim.
- The agent can also be run on one named claim.
- It looks up the sections of the wording and the manual it needs for each claim, instead of being given whole documents.
- A claim that hits a rate limit or a timeout waits and carries on from where it got to, as the same attempt, and one still hitting them after its waits stays in progress for the next dispatch. A claim that fails with any other error goes back to the queue and the same dispatch tries it once more.
- When it approves a payout over the limit, it stops and waits for a handler, keeping everything it has worked out. As soon as a handler signs off on the dashboard, it picks the claim back up from where it stopped and pays it. Between the sign-off and the payment the claim shows as in progress, and if the agent isn't running at that moment, it picks the claim up the next time it runs. The payment records who signed off and when. For now a handler can only sign off; rejecting a held payout comes later.
- If it is stopped partway through a claim, by a crash, a restart or Ctrl-C, it carries on with that claim from where it got to the next time it runs, and that doesn't count as a new attempt. A dispatch that was stopped is finished by the next one.
- Every model call's tokens and cost, and the time the agent spends on each claim, leaving out any wait for a sign-off, are recorded with the dispatch or evaluation they happened in.

## Evaluations

A handler can check the agent's work against our handlers' decisions on the Scoreboard page, on one of two labelled sets, whole or just its five tiny claims: the evaluation set (the 25 claims of the queue) or the held-out set. An evaluation works its own copies of the claims through the same agent as a dispatch. The copies never show in the queue, and nobody signs them off. Each evaluation is scored with the measures from our team's labs: how often the decision matches the handler's, how often the payout matches too, the cost of the mistakes, the share of claims decided straight through, and the cost and time per claim.

## Improving the agent

The claim agent's instructions, model and reasoning effort make up its configuration, kept in versions. Each version records what changed, the reason, who proposed it, who approved it and when, and every dispatch and evaluation records the version it used. The Configuration page shows the current version, every version with its held-out scores, and what each changed from the one before.

A judge grades each claim of an evaluation against the handler's reason and reference: a grade from F to A with a score from 0 to 3, and whether the agent gave the same grounds and the same section. The scoreboard shows the average grade beside the other measures.

On the Improvement page a handler starts a round of the improver, a second agent that follows a recipe: it reads the current version's scores on both sets and, from the evaluation set, the claims it got wrong and the five right ones it explained least well, with our handlers' decisions and reasons; then it proposes a change. Nothing it proposes takes effect until a handler approves it, and a rejection's reason goes back to it. An approved change is evaluated once on the evaluation set and twice on the held-out set, and code keeps it or rolls it back: a new version is kept when it meets the business objectives, at least one measure improves by more than its noise and none gets worse by more than its tolerance. The improver then proposes a new recipe, approved in the same way. The page shows where a round has got to as it happens, the rounds so far with their scores before and after, verdict and cost, a chart of each version tried, and the recipe's versions.

- Only one round is open at a time, and a round works to the settings as they stood when it started.
- Each round has a spending limit covering the improver, its evaluations and the judge. An evaluation likely to cost more than what's left is refused, and once the limit is spent no new claim starts.
- The improver can't change the objectives, the noise and tolerance, the spending limit, the models allowed, the approval limit, the evaluation sets or the judge.
- A round stopped before its verdict, by a handler or a restart, leaves the current version as it was.

## Signing in and settings

Handlers sign in with their email address and password, and every page needs a signed-in handler. The backend checks the handler on every action they take. Only a handler who can sign off payouts over the limit may sign one off, start or stop a round, approve or reject the improver's proposals, or change a setting; anyone else is told what they can't do and why.

The Settings page shows the platform's settings: the approval limit, the business objectives, the noise and tolerance, the spending limit for each round and how many claim agents work at once in the improver's evaluations. Each change records who made it and when. A new approval limit applies to decisions recorded after it. The page also lists the models the claim agent may use, and sets the appearance, which each browser remembers.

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

- A payout over the approval limit, a setting that starts at $1,000, needs a handler's sign-off. The agent can approve such a claim, but the payment waits until a handler signs off. The system must block the payment until then, even if the agent tries to pay.
- Decisions follow the policy wording, and the claims manual where the wording leaves a question open.
- Our handlers' own decisions on these claims are in `data/evals/`. We use them to check the agent's work. The claim agent must never see them. The improver reads the evaluation set's decisions and reasons, never the held-out set's, of which it sees only the scores. The dashboard shows both sets' decisions.
- Amounts are in US dollars.

## Our records

Everything is in `data/`, described in `data/README.md`: the claims queue, the policies, the customers, the plans, the handlers, the policy wording and the claims manual. The held-out claims in `data/evals/` are for checking the agent later and stay out of the queue.

## Not for now

- No real payments.
- No messages to customers.