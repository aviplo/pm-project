# Code quality: readable first, then DRY

These rules apply to all code in this repo, written by a person or an agent.

## Priority

1. Readable. A developer new to the file understands it on the first read, top to bottom, without opening other files to decode it.
2. DRY. Knowledge lives in one place.
3. Short. Fewer lines only when rules 1 and 2 are already met.

When DRY and readable conflict, readable wins. Two clear copies are better than one abstraction that needs explaining.

## Readability

- Names say what a thing is or does, in full words. No abbreviations except ones the whole project uses. No names like `data`, `tmp`, `handle`, `process`, `utils`.
- One function does one thing. If describing it needs the word "and", split it.
- Keep nesting to two levels. Use early returns and guard clauses instead of nested `if`.
- No clever code: no nested ternaries, no chained one-liners that need unpacking, no boolean flag parameters that change what a function does.
- No magic values. A number or string with meaning gets a named constant.
- Comments explain why, never what. If a comment explains what the code does, rename or restructure until the comment is unnecessary.
- Code reads in the order it runs: public entry point first, helpers below it.
- Be explicit. Prefer a few plain lines over a compact expression.

## DRY

- Before writing a helper, search the repo for one that already does it and use that.
- Extract shared code when the same logic appears a third time, or a second time if a change to one copy would always require changing the other.
- Deduplicate knowledge, not appearance. Two blocks that look alike but change for different reasons stay separate.
- A shared function has one clear purpose and a name that states it. Never merge two behaviours behind a parameter to avoid duplication.
- Constants, types, validation rules and API contracts are defined once and imported.

## Split into small files

- One router file per resource, one service module per use case area, one model per file. A route function validates, calls a service, and returns; it holds no business logic.
- Size limits, as a signal to split and not a target to hit: files up to about 200 lines, functions up to about 30 lines. Over the limit, split by responsibility, never by cutting a file arbitrarily in half.
- One file, one reason to change. Name the file after the one thing it holds.

## Before reporting a ticket done

Reread your own diff once as a reviewer and fix: any name that needs a comment to be understood, any function over the limit, any logic duplicated from elsewhere in the repo, any file that now holds two responsibilities.
