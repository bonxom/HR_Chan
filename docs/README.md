# Documentation

This directory is the shared engineering reference for developers and coding agents.
The root [README](../README.md) provides the introduction and quick start;
[AGENTS.md](../AGENTS.md) adds agent-specific instructions.

## Reading Paths

New contributors: read the [prototype quick start](guides/prototype-quickstart.md),
[architecture overview](architecture/overview.md),
[local development guide](guides/local-development.md), and
[workflow](engineering/workflow.md), then the conventions for your change.
Authentication work starts with the [authentication guide](guides/authentication.md).

Recruitment, candidate, and administration work starts with the
[business workflows](business/README.md). Follow the relevant use case and review
its handoffs and open decisions before writing a feature spec.

## Engineering Reference

The [Gmail demo setup guide](EMAIL_DEMO_SETUP.md) covers Gmail API delivery, company
aliases, account setup, and local/cloud operation for Project III.

| Document | Purpose |
| --- | --- |
| [Workflow](engineering/workflow.md) | Six steps, approval gates, scope changes, and handoff |
| [General conventions](engineering/conventions/general.md) | Scope, naming, dependencies, configuration, secrets, and documentation |
| [Backend conventions](engineering/conventions/backend.md) | Module/layer responsibilities, lifecycle, errors, and integrations |
| [Frontend conventions](engineering/conventions/frontend.md) | Feature/shared structure, routing, configuration, and data access |
| [Database conventions](engineering/conventions/database.md) | Schemas, transactions, migrations, and data preservation |
| [Testing conventions](engineering/conventions/testing.md) | Red/Green, verification commands, test environments, and evidence |
| [Architecture](architecture/overview.md) | Current system, implemented APIs, and remaining placeholders |
| [Project progress (VI)](TIEN_DO_DU_AN.md) | Vietnamese progress tracker covering completed, mocked, and pending work |
| [Prototype quick start](guides/prototype-quickstart.md) | Run the app and exercise the implemented flows |
| [Authentication](guides/authentication.md) | Identities, sessions, CSRF, email, audit, and operations |
| [Authentication decision](architecture/decisions/2026-11-15-stateful-jwt-authentication.md) | Why stateful JWT sessions were chosen |
| [Local development](guides/local-development.md) | Setup, ports, environment, migrations, and Docker |
| [CI/CD and deployment](guides/deployment.md) | GitHub Actions CI/CD, Docker Hub publishing, and self-hosted deployment |

## Work Records and Templates

Use the [spec template](engineering/templates/spec.md) and
[plan template](engineering/templates/plan.md) for new work.

- [Specs](superpowers/specs/): `YYYY-MM-DD-<topic>-design.md`.
- [Plans](superpowers/plans/): `YYYY-MM-DD-<topic>.md`, linked to the related spec.

Conventions describe current rules; architecture describes the current system;
specs and plans preserve individual task context. See the workflow for approval
and document-maintenance rules.
