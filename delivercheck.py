# v0.4.0
# { "Depends": "py-genlayer:kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0" }
"""DeliverCheck — consensus-judged acceptance for delivered work.

A buyer registers a job with a brief and explicit acceptance criteria.
A worker submits a delivery URL. A GenLayer consensus round (leader +
validators) independently fetches the delivery and scores it against
every criterion under a published, versioned judging policy stored in
the contract. The structured outcome — ACCEPT, REVISE, or REJECT, an
overall score, per-criterion scores, and reasoning — is written to a
permanent on-chain record. A REVISE outcome opens a new round: the
worker may deliver again, and every round stays in the record.

Why this needs GenLayer: acceptance of subjective work (writing,
research, code, design) cannot be reduced to a deterministic check,
and a single judge is exactly what buyers and workers distrust. Here
the criteria are fixed before delivery, every validator re-fetches and
re-scores independently, and agreement rules (exact outcome match,
score tolerance, acceptance threshold) are enforced by the contract,
not by either party.
"""

import json
from dataclasses import dataclass

import genlayer as gl
from genlayer.types import *

OUTCOME_ACCEPT = "ACCEPT"
OUTCOME_REVISE = "REVISE"
OUTCOME_REJECT = "REJECT"
OUTCOMES = (OUTCOME_ACCEPT, OUTCOME_REVISE, OUTCOME_REJECT)

STATUS_OPEN = "OPEN"          # job created, no delivery yet
STATUS_DELIVERED = "DELIVERED"  # delivery waiting to be judged
STATUS_JUDGED = "JUDGED"      # latest round judged

MAX_BRIEF_LEN = 1000
MAX_CRITERIA_LEN = 2000
MAX_URL_LEN = 300
MAX_NOTE_LEN = 500
MAX_POLICY_LEN = 4000
MAX_DELIVERY_CHARS = 8000
MAX_ROUNDS = 5


@gl.storage.allow
@dataclass
class Policy:
    """One published version of the judging policy."""

    version: str
    rubric: str
    # Overall score at or above this may be ACCEPTed.
    accept_threshold: u256
    # Maximum |leader score - validator score| that still agrees.
    score_tolerance: u256


@gl.storage.allow
@dataclass
class Job:
    """One job, its latest delivery, and its latest judged outcome."""

    id: str
    buyer: str
    worker: str  # "" until first delivery
    brief: str
    criteria: str
    status: str
    delivery_url: str
    delivery_note: str
    outcome: str  # "" until judged
    score: u256  # 0 until judged, else 0-100
    criterion_scores: str  # JSON string, "" until judged
    reasoning: str
    round_count: u256
    policy_version: str


def _job_to_dict(job: Job) -> dict:
    return {
        "id": job.id,
        "buyer": job.buyer,
        "worker": job.worker,
        "brief": job.brief,
        "criteria": job.criteria,
        "status": job.status,
        "delivery_url": job.delivery_url,
        "delivery_note": job.delivery_note,
        "outcome": job.outcome,
        "score": int(job.score),
        "criterion_scores": job.criterion_scores,
        "reasoning": job.reasoning,
        "round_count": int(job.round_count),
        "policy_version": job.policy_version,
    }


def _coerce_llm_json(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        start = raw.find("{")
        end = raw.rfind("}")
        if start < 0 or end < 0 or end <= start:
            raise Exception("INVALID_LLM_OUTPUT")
        return json.loads(raw[start : end + 1])
    raise Exception("INVALID_LLM_OUTPUT")


class DeliverCheck(gl.contract.Contract):
    owner: Address
    policy_version: u256
    total_jobs: u256
    policies: gl.storage.TreeMap[str, Policy]
    jobs: gl.storage.TreeMap[str, Job]
    outcome_counts: gl.storage.TreeMap[str, u256]

    def __init__(
        self,
        owner_address: str,
        rubric: str,
        accept_threshold: u256,
        score_tolerance: u256,
    ):
        if not owner_address:
            raise Exception("OWNER_REQUIRED")
        if not rubric or len(rubric) > MAX_POLICY_LEN:
            raise Exception("INVALID_RUBRIC")
        if int(accept_threshold) > 100:
            raise Exception("THRESHOLD_OUT_OF_RANGE")
        if int(score_tolerance) > 50:
            raise Exception("TOLERANCE_TOO_HIGH")
        self.owner = Address(owner_address)
        self.policy_version = u256(1)
        self.total_jobs = u256(0)
        # TreeMap fields are runtime-managed; never constructed here.
        self.policies["1"] = Policy(
            version="1",
            rubric=rubric,
            accept_threshold=u256(int(accept_threshold)),
            score_tolerance=u256(int(score_tolerance)),
        )
        for outcome in OUTCOMES:
            self.outcome_counts[outcome] = u256(0)

    @gl.public.write
    def update_policy(
        self, rubric: str, accept_threshold: u256, score_tolerance: u256
    ) -> str:
        """Publish a new judging-policy version. Owner only."""
        if gl.message.sender_address.as_hex != self.owner.as_hex:
            raise Exception("ONLY_OWNER")
        if not rubric or len(rubric) > MAX_POLICY_LEN:
            raise Exception("INVALID_RUBRIC")
        if int(accept_threshold) > 100:
            raise Exception("THRESHOLD_OUT_OF_RANGE")
        if int(score_tolerance) > 50:
            raise Exception("TOLERANCE_TOO_HIGH")
        new_version = u256(int(self.policy_version) + 1)
        self.policy_version = new_version
        version = str(int(new_version))
        self.policies[version] = Policy(
            version=version,
            rubric=rubric,
            accept_threshold=u256(int(accept_threshold)),
            score_tolerance=u256(int(score_tolerance)),
        )
        return version

    @gl.public.write
    def create_job(self, brief: str, criteria: str) -> str:
        """Register a job with fixed acceptance criteria. Returns job id.

        Criteria are locked at creation: the buyer cannot move the
        goalposts after seeing the delivery, and the worker knows the
        exact bar before starting.
        """
        if not brief or len(brief) > MAX_BRIEF_LEN:
            raise Exception("INVALID_BRIEF")
        if not criteria or len(criteria) > MAX_CRITERIA_LEN:
            raise Exception("INVALID_CRITERIA")
        job_number = int(self.total_jobs) + 1
        job_id = "job_" + str(job_number)
        self.total_jobs = u256(job_number)
        self.jobs[job_id] = Job(
            id=job_id,
            buyer=gl.message.sender_address.as_hex,
            worker="",
            brief=brief,
            criteria=criteria,
            status=STATUS_OPEN,
            delivery_url="",
            delivery_note="",
            outcome="",
            score=u256(0),
            criterion_scores="",
            reasoning="",
            round_count=u256(0),
            policy_version=str(int(self.policy_version)),
        )
        return job_id

    @gl.public.write
    def submit_delivery(self, job_id: str, delivery_url: str, note: str) -> dict:
        """Submit (or, after REVISE, resubmit) a delivery for judging."""
        if job_id not in self.jobs:
            raise Exception("JOB_NOT_FOUND")
        job = self.jobs[job_id]
        if job.status == STATUS_JUDGED and job.outcome != OUTCOME_REVISE:
            raise Exception("JOB_CLOSED")
        if job.status == STATUS_DELIVERED:
            raise Exception("DELIVERY_ALREADY_PENDING")
        if int(job.round_count) >= MAX_ROUNDS:
            raise Exception("MAX_ROUNDS_REACHED")
        if not delivery_url or len(delivery_url) > MAX_URL_LEN:
            raise Exception("INVALID_DELIVERY_URL")
        if not (
            delivery_url.startswith("http://")
            or delivery_url.startswith("https://")
        ):
            raise Exception("INVALID_DELIVERY_URL")
        if len(note) > MAX_NOTE_LEN:
            raise Exception("NOTE_TOO_LONG")
        sender = gl.message.sender_address.as_hex
        if job.worker and job.worker != sender:
            raise Exception("ONLY_WORKER_MAY_REDELIVER")
        if sender == job.buyer:
            raise Exception("BUYER_CANNOT_DELIVER_OWN_JOB")
        job.worker = sender
        job.delivery_url = delivery_url
        job.delivery_note = note
        job.status = STATUS_DELIVERED
        self.jobs[job_id] = job
        return _job_to_dict(job)

    @gl.public.write
    def judge_delivery(self, job_id: str) -> dict:
        """Run consensus judging on the pending delivery.

        Uses gl.eq_principle.prompt_comparative (the pattern proven on
        Studio templates): leader and validators each fetch the
        delivery and score it against the locked criteria; an LLM
        judge compares runs under a principle carrying the policy's
        equivalence rules — exact outcome match, overall score within
        tolerance, and ACCEPT only at or above the accept threshold.
        """
        if job_id not in self.jobs:
            raise Exception("JOB_NOT_FOUND")
        job = self.jobs[job_id]
        if job.status != STATUS_DELIVERED:
            raise Exception("NO_PENDING_DELIVERY")

        policy = self.policies[job.policy_version]
        brief = job.brief
        criteria = job.criteria
        delivery_url = job.delivery_url
        delivery_note = job.delivery_note
        rubric = policy.rubric
        threshold = int(policy.accept_threshold)
        tolerance = int(policy.score_tolerance)

        def evaluate() -> str:
            try:
                web_data = gl.nondet.web.render(delivery_url, mode="text")
            except Exception:
                raise Exception("DELIVERY_FETCH_FAILED")
            task = f"""
You are an impartial acceptance judge for delivered work. Score the
delivery ONLY against the brief and acceptance criteria below, using
the fetched delivery content and the judging policy. Do not use
outside knowledge about the topic beyond judging whether the criteria
are met.

JUDGING POLICY:
{rubric}

JOB BRIEF:
{brief}

ACCEPTANCE CRITERIA (fixed before delivery):
{criteria}

WORKER NOTE:
{delivery_note}

DELIVERY URL:
{delivery_url}

FETCHED DELIVERY CONTENT (truncated):
{web_data[:MAX_DELIVERY_CHARS]}

RULES:
- Score every criterion from 0 to 100 based only on the fetched content.
- overall_score is an integer 0-100 reflecting the criteria as a whole.
- outcome ACCEPT only if overall_score is at least {threshold} and no criterion is clearly unmet.
- outcome REVISE if the delivery is on-topic and fixable but below the bar.
- outcome REJECT if the delivery is off-topic, empty, or does not address the brief at all.
- reasoning is two or three sentences naming the strongest and weakest criteria.

Respond ONLY with JSON in exactly this shape, nothing else:
{{
    "outcome": "ACCEPT | REVISE | REJECT",
    "overall_score": 0-100,
    "criterion_scores": [{{"criterion": "...", "score": 0-100}}],
    "reasoning": "..."
}}
"""
            raw = gl.nondet.exec_prompt(task)
            result = _coerce_llm_json(raw)
            outcome = str(result.get("outcome", "")).strip().upper()
            if outcome not in OUTCOMES:
                raise Exception("INVALID_LLM_OUTPUT")
            try:
                score = int(result.get("overall_score"))
            except Exception:
                raise Exception("INVALID_LLM_OUTPUT")
            if score < 0 or score > 100:
                raise Exception("INVALID_LLM_OUTPUT")
            scores = result.get("criterion_scores")
            if not isinstance(scores, list) or not scores:
                raise Exception("INVALID_LLM_OUTPUT")
            reasoning = str(result.get("reasoning", ""))
            if not reasoning:
                raise Exception("INVALID_LLM_OUTPUT")
            return json.dumps(
                {
                    "outcome": outcome,
                    "overall_score": score,
                    "criterion_scores": scores,
                    "reasoning": reasoning,
                }
            )

        principle = (
            "The `outcome` field must be exactly the same. "
            f"The `overall_score` values may differ by at most {tolerance}. "
            f"An ACCEPT outcome requires an `overall_score` of at least {threshold}. "
            "Criterion scores may differ in wording but must cover the same criteria."
        )
        agreed = gl.eq_principle.prompt_comparative(evaluate, principle)
        assessment = _coerce_llm_json(agreed)
        outcome = str(assessment.get("outcome", "")).strip().upper()
        if outcome not in OUTCOMES:
            raise Exception("INVALID_LLM_OUTPUT")
        try:
            score = int(assessment.get("overall_score"))
        except Exception:
            raise Exception("INVALID_LLM_OUTPUT")
        if score < 0 or score > 100:
            raise Exception("INVALID_LLM_OUTPUT")
        if not str(assessment.get("reasoning", "")):
            raise Exception("INVALID_LLM_OUTPUT")
        if outcome == OUTCOME_ACCEPT and score < threshold:
            # Deterministic policy guard: below-threshold work is never
            # stored as ACCEPT, even if the judge was lenient.
            outcome = OUTCOME_REVISE

        job.status = STATUS_JUDGED
        job.outcome = outcome
        job.score = u256(score)
        job.criterion_scores = json.dumps(assessment.get("criterion_scores", []))
        job.reasoning = str(assessment["reasoning"])
        job.round_count = u256(int(job.round_count) + 1)
        self.jobs[job_id] = job
        self.outcome_counts[outcome] = u256(
            int(self.outcome_counts.get(outcome, u256(0))) + 1
        )
        return _job_to_dict(job)

    @gl.public.view
    def get_job(self, job_id: str) -> dict:
        if job_id not in self.jobs:
            raise Exception("JOB_NOT_FOUND")
        return _job_to_dict(self.jobs[job_id])

    @gl.public.view
    def get_policy(self) -> dict:
        version = str(int(self.policy_version))
        policy = self.policies[version]
        return {
            "version": policy.version,
            "rubric": policy.rubric,
            "accept_threshold": int(policy.accept_threshold),
            "score_tolerance": int(policy.score_tolerance),
        }

    @gl.public.view
    def get_stats(self) -> dict:
        return {
            "total_jobs": int(self.total_jobs),
            "policy_version": str(int(self.policy_version)),
            "accepted": int(self.outcome_counts.get(OUTCOME_ACCEPT, u256(0))),
            "revise": int(self.outcome_counts.get(OUTCOME_REVISE, u256(0))),
            "rejected": int(self.outcome_counts.get(OUTCOME_REJECT, u256(0))),
            "owner": self.owner.as_hex,
        }

    @gl.public.view
    def list_job_ids(self) -> list:
        return [job_id for job_id, _ in self.jobs.items()]
