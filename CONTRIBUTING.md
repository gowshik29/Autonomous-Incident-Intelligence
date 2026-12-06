# Contributing to OpsPilot AI

Thank you for contributing to OpsPilot AI. Please adhere to the project's core engineering and zero-cost principles:

## Non-Negotiable Guidelines
1. **Zero paid dependencies:** Do not introduce paid LLM APIs, paid SaaS monitoring, paid vector databases, or non-commercial (`CC-BY-NC`) model weights.
2. **Verify licenses:** Update `FREE_TIER_AUDIT.md` whenever adding a new dependency or model.
3. **Deterministic security:** Authorization, risk classification, and approval validation must remain in deterministic Python code—never delegated to an LLM.
4. **No secrets in code:** Use `.env.example` placeholders only; never commit `.env` files or credentials.
5. **Measured evidence only:** Never fabricate evaluation scores or benchmark numbers.

## Local Development Workflow

```bash
make install
make lint
make security-scan
make test
```

## Pull Request Checklist
- [ ] `make lint` (`ruff check`) passes with zero warnings.
- [ ] `make security-scan` (`bandit -r backend -ll`) passes with zero medium/high findings.
- [ ] Unit, integration, and security tests pass (`make test`).
- [ ] `FREE_TIER_AUDIT.md` and `PROJECT_STATUS.md` updated if dependencies or milestones changed.
