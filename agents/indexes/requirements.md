# Requirements index

| Document | Contents |
|----------|----------|
| [00-overview.md](../../docs/requirements/00-overview.md) | Goals, in/out of scope, inspiration |
| [01-functional.md](../../docs/requirements/01-functional.md) | Features, API flows, opt-in flags, error handling, dbt rules |
| [02-non-functional.md](../../docs/requirements/02-non-functional.md) | Performance, security, deployment |
| [03-raw-sql-expected.md](../../docs/requirements/03-raw-sql-expected.md) | Raw PostgreSQL DDL as Expected schema (`BR-SQL-001`–`011`) |
| [CHANGELOG.md](../../docs/requirements/CHANGELOG.md) | Requirement change history |

## Business rule identifiers (quick lookup)

| Prefix | Topic | Document |
|--------|-------|----------|
| `BR-SQL-*` | Raw SQL CLI/library, scratch schema, PostgreSQL-only | `03-raw-sql-expected.md` |
| `BR-DBT-*` | dbt schema.yml generation | `01-functional.md` (dbt section) |

Functional requirements in `01-functional.md` also define behavior for compare/apply, flags, transactions, and skipped-step severity without separate BR IDs.

**Index:** [../INDEX.md](../INDEX.md)
