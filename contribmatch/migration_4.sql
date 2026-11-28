CREATE TABLE provider_budget_ledger (
    id TEXT PRIMARY KEY,
    budget_day TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    reserved_micro_usd INTEGER NOT NULL CHECK(reserved_micro_usd > 0),
    charged_micro_usd INTEGER NOT NULL CHECK(charged_micro_usd >= 0 AND charged_micro_usd <= reserved_micro_usd),
    status TEXT NOT NULL CHECK(status IN ('reserved','reconciled','conservative')),
    input_tokens INTEGER,
    output_tokens INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_provider_budget_day ON provider_budget_ledger(budget_day);
