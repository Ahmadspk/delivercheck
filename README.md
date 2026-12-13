# DeliverCheck — consensus-judged acceptance for delivered work

DeliverCheck is a GenLayer Intelligent Contract that judges whether delivered
work meets acceptance criteria that were locked before the delivery existed.

## Problem

Acceptance of subjective work — writing, research, code, design — cannot be
reduced to a deterministic check, and a single human judge is exactly what
buyers and workers distrust. Criteria get moved after delivery; payment
disputes follow.

## How it works

1. **Buyer creates a job** (`create_job`): brief + explicit acceptance
   criteria. Criteria are locked at creation and cannot be edited.
2. **Worker submits a delivery** (`submit_delivery`): a public URL plus a
   short note. The buyer cannot deliver their own job; only the first worker
   may redeliver after a REVISE outcome.
3. **Consensus judges** (`judge_delivery`): the leader and every validator
   independently fetch the delivery URL and score each criterion under the
   contract's published, versioned judging policy. Agreement uses
   `gl.eq_principle.prompt_comparative` with a principle carrying the policy
   rules: exact outcome match (ACCEPT / REVISE / REJECT), overall score
   within tolerance, ACCEPT only at or above the accept threshold.
4. **Outcome is stored permanently**: outcome, overall score, per-criterion
   scores, reasoning, round count. REVISE opens a new round (max 5); ACCEPT
   and REJECT close the job.

Deterministic guards in the contract (not left to the LLM): a below-threshold
score can never be stored as ACCEPT; invalid LLM output raises instead of
storing a verdict; a failed delivery fetch raises `DELIVERY_FETCH_FAILED`
and stores nothing.

## Policy versioning

The judging rubric, accept threshold, and score tolerance are stored as
versioned policy. The owner may publish a new version; existing jobs keep
the policy version they were created under, so rules never change mid-job.

## Deployment (GenLayer Studio, chain 61999)

- Contract: `0x98c1bFC611409d8244E7fdc863ab18FBb753d413`
- Deploy tx: `0x5e9c430a2aef456c976ef52c8acc23d98cf4f34bf8ba54bca601fdf94ac5d997`
- Explorer: https://explorer-studio.genlayer.com/address/0x98c1bFC611409d8244E7fdc863ab18FBb753d413
- Constructor: owner `0xFe56096daaAb23660813f84FfDB70A1288Aa579A`,
  accept threshold 70, score tolerance 15.

## Verified live flow

See `test-results.json`: job created, delivery submitted from a separate
worker account, consensus judging finalized, outcome read back from chain
state via `get_job` / `get_stats`.
