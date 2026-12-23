# Design Decisions

## 1. Task Decomposition Strategy

**Approach chosen:** [Your approach]

**Planner prompt:** [Key elements]

**Validation:** [How you verify plan quality]

---

## 2. Dependency Management

**Approach chosen:** [Your approach]

**Data passing:** [How outputs flow to dependent steps]

**Cycle detection:** [How you prevent cycles]

---

## 3. Parallel Execution

**Approach chosen:** [Your approach]

**Concurrency limit:** [If any]

**Error handling:** [What happens when parallel step fails]

---

## 4. Failure Recovery

**Approach chosen:** [Retry/skip/fail/replan]

**Retry logic:** [If retrying, how]

**Partial results:** [How handled]

---

## 5. One Thing I Would Do Differently With More Time

[Be honest - what did you skip or simplify?]

---

## Code Structure Rules

**`domain/` imports nothing from FastAPI, SQLAlchemy or the LLM adapter.** Plan validation and
scheduling are plain functions over plain values, so their tests run in milliseconds with no
mocks.

**Dependencies point inward.** Routes call services; services call domain, repositories and
adapters. Nothing in `domain/` calls outward.
