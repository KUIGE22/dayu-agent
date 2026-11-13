"""原 Main 0006–0008 新增的键、索引及 CHECK 名称预期。"""

# 来源为冻结 Main 2ef42916 的 0006、0007、0008 升级 SQL。
# 外键定义采用 PostgreSQL 16 的目录拼写，读取时使用固定 search_path 保留目标 schema。
_LATER_KEY_CONSTRAINTS: tuple[tuple[str, str, str, str], ...] = (
    (
        "candidate_intake_receipts", "fk_candidate_intake_receipts_candidate", "f",
        "FOREIGN KEY (tenant_id, company_id, candidate_id) REFERENCES dayu_platform.research_candidates(tenant_id, "
        "company_id, id) ON DELETE RESTRICT",
    ),
    (
        "candidate_intake_receipts", "fk_candidate_intake_receipts_company_id_companies", "f",
        "FOREIGN KEY (company_id) REFERENCES dayu_platform.companies(id) ON DELETE RESTRICT",
    ),
    (
        "candidate_intake_receipts", "fk_candidate_intake_receipts_security", "f",
        "FOREIGN KEY (company_id, security_id, security_ticker) REFERENCES dayu_platform.securities(company_id, "
        "id, ticker) ON DELETE RESTRICT",
    ),
    (
        "candidate_intake_receipts", "fk_candidate_intake_receipts_tenant_id_organizations", "f",
        "FOREIGN KEY (tenant_id) REFERENCES dayu_platform.organizations(id) ON DELETE RESTRICT",
    ),
    (
        "candidate_intake_receipts", "pk_candidate_intake_receipts", "p",
        "PRIMARY KEY (tenant_id, operation_id)",
    ),
    (
        "candidate_intake_receipts", "uq_candidate_intake_receipts_tenant_candidate", "u",
        "UNIQUE (tenant_id, candidate_id)",
    ),
    (
        "claim_conflicts", "fk_claim_conflicts_company_id_companies", "f",
        "FOREIGN KEY (company_id) REFERENCES dayu_platform.companies(id) ON DELETE RESTRICT",
    ),
    (
        "claim_conflicts", "fk_claim_conflicts_left", "f",
        "FOREIGN KEY (tenant_id, company_id, left_version_id) REFERENCES dayu_platform.claim_versions(tenant_id, "
        "company_id, id) ON DELETE RESTRICT",
    ),
    (
        "claim_conflicts", "fk_claim_conflicts_resolution_link", "f",
        "FOREIGN KEY (tenant_id, company_id, resolution_new_version_id, resolution_new_link_id) REFERENCES "
        "dayu_platform.evidence_links(tenant_id, company_id, claim_version_id, id) ON DELETE RESTRICT",
    ),
    (
        "claim_conflicts", "fk_claim_conflicts_reviewer", "f",
        "FOREIGN KEY (tenant_id, resolution_reviewer_user_id) REFERENCES dayu_platform.users(tenant_id, id) ON "
        "DELETE RESTRICT",
    ),
    (
        "claim_conflicts", "fk_claim_conflicts_reviewer_token", "f",
        "FOREIGN KEY (tenant_id, resolution_reviewer_token_id) REFERENCES dayu_platform.api_tokens(tenant_id, id) "
        "ON DELETE RESTRICT",
    ),
    (
        "claim_conflicts", "fk_claim_conflicts_right", "f",
        "FOREIGN KEY (tenant_id, company_id, right_version_id) REFERENCES dayu_platform.claim_versions(tenant_id, "
        "company_id, id) ON DELETE RESTRICT",
    ),
    (
        "claim_conflicts", "fk_claim_conflicts_tenant_id_organizations", "f",
        "FOREIGN KEY (tenant_id) REFERENCES dayu_platform.organizations(id) ON DELETE RESTRICT",
    ),
    (
        "claim_conflicts", "pk_claim_conflicts", "p",
        "PRIMARY KEY (id)",
    ),
    (
        "claim_conflicts", "uq_claim_conflicts_operation", "u",
        "UNIQUE (tenant_id, operation_id)",
    ),
    (
        "claim_conflicts", "uq_claim_conflicts_pair", "u",
        "UNIQUE (tenant_id, company_id, left_version_id, right_version_id)",
    ),
    (
        "claim_conflicts", "uq_claim_conflicts_tenant_company_id", "u",
        "UNIQUE (tenant_id, company_id, id)",
    ),
    (
        "claim_versions", "fk_claim_versions_author", "f",
        "FOREIGN KEY (tenant_id, author_user_id) REFERENCES dayu_platform.users(tenant_id, id) ON DELETE RESTRICT",
    ),
    (
        "claim_versions", "fk_claim_versions_author_token", "f",
        "FOREIGN KEY (tenant_id, author_auth_token_id) REFERENCES dayu_platform.api_tokens(tenant_id, id) ON "
        "DELETE RESTRICT",
    ),
    (
        "claim_versions", "fk_claim_versions_claim", "f",
        "FOREIGN KEY (tenant_id, company_id, claim_id) REFERENCES dayu_platform.claims(tenant_id, company_id, id) "
        "ON DELETE RESTRICT",
    ),
    (
        "claim_versions", "fk_claim_versions_company_id_companies", "f",
        "FOREIGN KEY (company_id) REFERENCES dayu_platform.companies(id) ON DELETE RESTRICT",
    ),
    (
        "claim_versions", "fk_claim_versions_copy_source", "f",
        "FOREIGN KEY (tenant_id, company_id, claim_id, copy_source_version_id) REFERENCES "
        "dayu_platform.claim_versions(tenant_id, company_id, claim_id, id) ON DELETE RESTRICT",
    ),
    (
        "claim_versions", "fk_claim_versions_reviewer", "f",
        "FOREIGN KEY (tenant_id, reviewer_user_id) REFERENCES dayu_platform.users(tenant_id, id) ON DELETE RESTRICT",
    ),
    (
        "claim_versions", "fk_claim_versions_reviewer_token", "f",
        "FOREIGN KEY (tenant_id, reviewer_token_id) REFERENCES dayu_platform.api_tokens(tenant_id, id) ON DELETE "
        "RESTRICT",
    ),
    (
        "claim_versions", "fk_claim_versions_tenant_id_organizations", "f",
        "FOREIGN KEY (tenant_id) REFERENCES dayu_platform.organizations(id) ON DELETE RESTRICT",
    ),
    (
        "claim_versions", "pk_claim_versions", "p",
        "PRIMARY KEY (id)",
    ),
    (
        "claim_versions", "uq_claim_versions_claim_id", "u",
        "UNIQUE (tenant_id, company_id, claim_id, id)",
    ),
    (
        "claim_versions", "uq_claim_versions_claim_version", "u",
        "UNIQUE (tenant_id, claim_id, version_no)",
    ),
    (
        "claim_versions", "uq_claim_versions_operation", "u",
        "UNIQUE (tenant_id, operation_id)",
    ),
    (
        "claim_versions", "uq_claim_versions_tenant_company_id", "u",
        "UNIQUE (tenant_id, company_id, id)",
    ),
    (
        "claims", "fk_claims_company_id_companies", "f",
        "FOREIGN KEY (company_id) REFERENCES dayu_platform.companies(id) ON DELETE RESTRICT",
    ),
    (
        "claims", "fk_claims_tenant_id_organizations", "f",
        "FOREIGN KEY (tenant_id) REFERENCES dayu_platform.organizations(id) ON DELETE RESTRICT",
    ),
    (
        "claims", "pk_claims", "p",
        "PRIMARY KEY (id)",
    ),
    (
        "claims", "uq_claims_tenant_company_id", "u",
        "UNIQUE (tenant_id, company_id, id)",
    ),
    (
        "evidence_links", "fk_evidence_links_company_id_companies", "f",
        "FOREIGN KEY (company_id) REFERENCES dayu_platform.companies(id) ON DELETE RESTRICT",
    ),
    (
        "evidence_links", "fk_evidence_links_fact", "f",
        "FOREIGN KEY (tenant_id, company_id, fact_id) REFERENCES dayu_platform.facts(tenant_id, company_id, id) ON "
        "DELETE RESTRICT",
    ),
    (
        "evidence_links", "fk_evidence_links_security_ticker", "f",
        "FOREIGN KEY (company_id, security_id, locator_ticker) REFERENCES dayu_platform.securities(company_id, id, "
        "ticker) ON DELETE RESTRICT",
    ),
    (
        "evidence_links", "fk_evidence_links_tenant_id_organizations", "f",
        "FOREIGN KEY (tenant_id) REFERENCES dayu_platform.organizations(id) ON DELETE RESTRICT",
    ),
    (
        "evidence_links", "fk_evidence_links_version", "f",
        "FOREIGN KEY (tenant_id, company_id, claim_version_id) REFERENCES dayu_platform.claim_versions(tenant_id, "
        "company_id, id) ON DELETE RESTRICT",
    ),
    (
        "evidence_links", "pk_evidence_links", "p",
        "PRIMARY KEY (id)",
    ),
    (
        "evidence_links", "uq_evidence_links_tenant_company_id", "u",
        "UNIQUE (tenant_id, company_id, id)",
    ),
    (
        "evidence_links", "uq_evidence_links_version_id", "u",
        "UNIQUE (tenant_id, company_id, claim_version_id, id)",
    ),
    (
        "facts", "fk_facts_company_id_companies", "f",
        "FOREIGN KEY (company_id) REFERENCES dayu_platform.companies(id) ON DELETE RESTRICT",
    ),
    (
        "facts", "fk_facts_prior", "f",
        "FOREIGN KEY (tenant_id, company_id, prior_fact_id) REFERENCES dayu_platform.facts(tenant_id, company_id, "
        "id) ON DELETE RESTRICT",
    ),
    (
        "facts", "fk_facts_security_ticker", "f",
        "FOREIGN KEY (company_id, security_id, locator_ticker) REFERENCES dayu_platform.securities(company_id, id, "
        "ticker) ON DELETE RESTRICT",
    ),
    (
        "facts", "fk_facts_tenant_id_organizations", "f",
        "FOREIGN KEY (tenant_id) REFERENCES dayu_platform.organizations(id) ON DELETE RESTRICT",
    ),
    (
        "facts", "fk_facts_verifier", "f",
        "FOREIGN KEY (tenant_id, verifier_user_id) REFERENCES dayu_platform.users(tenant_id, id) ON DELETE RESTRICT",
    ),
    (
        "facts", "pk_facts", "p",
        "PRIMARY KEY (id)",
    ),
    (
        "facts", "uq_facts_series_revision", "u",
        "UNIQUE (tenant_id, company_id, fact_series_id, revision_no)",
    ),
    (
        "facts", "uq_facts_tenant_company_id", "u",
        "UNIQUE (tenant_id, company_id, id)",
    ),
    (
        "facts", "uq_facts_tenant_operation", "u",
        "UNIQUE (tenant_id, operation_id)",
    ),
    (
        "research_candidates", "fk_research_candidates_company_id_companies", "f",
        "FOREIGN KEY (company_id) REFERENCES dayu_platform.companies(id) ON DELETE RESTRICT",
    ),
    (
        "research_candidates", "fk_research_candidates_tenant_id_organizations", "f",
        "FOREIGN KEY (tenant_id) REFERENCES dayu_platform.organizations(id) ON DELETE RESTRICT",
    ),
    (
        "research_candidates", "pk_research_candidates", "p",
        "PRIMARY KEY (id)",
    ),
    (
        "research_candidates", "uq_research_candidates_operation", "u",
        "UNIQUE (tenant_id, operation_id)",
    ),
    (
        "research_candidates", "uq_research_candidates_tenant_company_id", "u",
        "UNIQUE (tenant_id, company_id, id)",
    ),
    (
        "securities", "uq_securities_company_id_id_ticker", "u",
        "UNIQUE (company_id, id, ticker)",
    ),
)

# 主键和 UNIQUE 的支撑索引，以及 0007 的五条独立索引。
_LATER_INDEXES: tuple[tuple[str, str, str], ...] = (
    (
        "candidate_intake_receipts", "pk_candidate_intake_receipts",
        "CREATE UNIQUE INDEX pk_candidate_intake_receipts ON dayu_platform.candidate_intake_receipts USING btree "
        "(tenant_id, operation_id)",
    ),
    (
        "candidate_intake_receipts", "uq_candidate_intake_receipts_tenant_candidate",
        "CREATE UNIQUE INDEX uq_candidate_intake_receipts_tenant_candidate ON "
        "dayu_platform.candidate_intake_receipts USING btree (tenant_id, candidate_id)",
    ),
    (
        "claim_conflicts", "pk_claim_conflicts",
        "CREATE UNIQUE INDEX pk_claim_conflicts ON dayu_platform.claim_conflicts USING btree (id)",
    ),
    (
        "claim_conflicts", "uq_claim_conflicts_operation",
        "CREATE UNIQUE INDEX uq_claim_conflicts_operation ON dayu_platform.claim_conflicts USING btree (tenant_id, "
        "operation_id)",
    ),
    (
        "claim_conflicts", "uq_claim_conflicts_pair",
        "CREATE UNIQUE INDEX uq_claim_conflicts_pair ON dayu_platform.claim_conflicts USING btree (tenant_id, "
        "company_id, left_version_id, right_version_id)",
    ),
    (
        "claim_conflicts", "uq_claim_conflicts_resolution_operation",
        "CREATE UNIQUE INDEX uq_claim_conflicts_resolution_operation ON dayu_platform.claim_conflicts USING btree "
        "(tenant_id, resolution_operation_id) WHERE (resolution_operation_id IS NOT NULL)",
    ),
    (
        "claim_conflicts", "uq_claim_conflicts_tenant_company_id",
        "CREATE UNIQUE INDEX uq_claim_conflicts_tenant_company_id ON dayu_platform.claim_conflicts USING btree "
        "(tenant_id, company_id, id)",
    ),
    (
        "claim_versions", "ix_claim_versions_current",
        "CREATE INDEX ix_claim_versions_current ON dayu_platform.claim_versions USING btree (tenant_id, "
        "company_id, claim_id, version_no)",
    ),
    (
        "claim_versions", "pk_claim_versions",
        "CREATE UNIQUE INDEX pk_claim_versions ON dayu_platform.claim_versions USING btree (id)",
    ),
    (
        "claim_versions", "uq_claim_versions_claim_id",
        "CREATE UNIQUE INDEX uq_claim_versions_claim_id ON dayu_platform.claim_versions USING btree (tenant_id, "
        "company_id, claim_id, id)",
    ),
    (
        "claim_versions", "uq_claim_versions_claim_version",
        "CREATE UNIQUE INDEX uq_claim_versions_claim_version ON dayu_platform.claim_versions USING btree "
        "(tenant_id, claim_id, version_no)",
    ),
    (
        "claim_versions", "uq_claim_versions_operation",
        "CREATE UNIQUE INDEX uq_claim_versions_operation ON dayu_platform.claim_versions USING btree (tenant_id, "
        "operation_id)",
    ),
    (
        "claim_versions", "uq_claim_versions_tenant_company_id",
        "CREATE UNIQUE INDEX uq_claim_versions_tenant_company_id ON dayu_platform.claim_versions USING btree "
        "(tenant_id, company_id, id)",
    ),
    (
        "claims", "pk_claims",
        "CREATE UNIQUE INDEX pk_claims ON dayu_platform.claims USING btree (id)",
    ),
    (
        "claims", "uq_claims_tenant_company_id",
        "CREATE UNIQUE INDEX uq_claims_tenant_company_id ON dayu_platform.claims USING btree (tenant_id, "
        "company_id, id)",
    ),
    (
        "evidence_links", "pk_evidence_links",
        "CREATE UNIQUE INDEX pk_evidence_links ON dayu_platform.evidence_links USING btree (id)",
    ),
    (
        "evidence_links", "uq_evidence_links_direct_digest",
        "CREATE UNIQUE INDEX uq_evidence_links_direct_digest ON dayu_platform.evidence_links USING btree "
        "(tenant_id, claim_version_id, relation, security_id, locator_index_digest) WHERE (fact_id IS NULL)",
    ),
    (
        "evidence_links", "uq_evidence_links_fact_target",
        "CREATE UNIQUE INDEX uq_evidence_links_fact_target ON dayu_platform.evidence_links USING btree (tenant_id, "
        "claim_version_id, relation, fact_id) WHERE (fact_id IS NOT NULL)",
    ),
    (
        "evidence_links", "uq_evidence_links_tenant_company_id",
        "CREATE UNIQUE INDEX uq_evidence_links_tenant_company_id ON dayu_platform.evidence_links USING btree "
        "(tenant_id, company_id, id)",
    ),
    (
        "evidence_links", "uq_evidence_links_version_id",
        "CREATE UNIQUE INDEX uq_evidence_links_version_id ON dayu_platform.evidence_links USING btree (tenant_id, "
        "company_id, claim_version_id, id)",
    ),
    (
        "facts", "ix_facts_scope_series",
        "CREATE INDEX ix_facts_scope_series ON dayu_platform.facts USING btree (tenant_id, company_id, "
        "fact_series_id, revision_no)",
    ),
    (
        "facts", "pk_facts",
        "CREATE UNIQUE INDEX pk_facts ON dayu_platform.facts USING btree (id)",
    ),
    (
        "facts", "uq_facts_series_revision",
        "CREATE UNIQUE INDEX uq_facts_series_revision ON dayu_platform.facts USING btree (tenant_id, company_id, "
        "fact_series_id, revision_no)",
    ),
    (
        "facts", "uq_facts_tenant_company_id",
        "CREATE UNIQUE INDEX uq_facts_tenant_company_id ON dayu_platform.facts USING btree (tenant_id, company_id, id)",
    ),
    (
        "facts", "uq_facts_tenant_operation",
        "CREATE UNIQUE INDEX uq_facts_tenant_operation ON dayu_platform.facts USING btree (tenant_id, operation_id)",
    ),
    (
        "research_candidates", "pk_research_candidates",
        "CREATE UNIQUE INDEX pk_research_candidates ON dayu_platform.research_candidates USING btree (id)",
    ),
    (
        "research_candidates", "uq_research_candidates_operation",
        "CREATE UNIQUE INDEX uq_research_candidates_operation ON dayu_platform.research_candidates USING btree "
        "(tenant_id, operation_id)",
    ),
    (
        "research_candidates", "uq_research_candidates_tenant_company_id",
        "CREATE UNIQUE INDEX uq_research_candidates_tenant_company_id ON dayu_platform.research_candidates USING "
        "btree (tenant_id, company_id, id)",
    ),
    (
        "securities", "uq_securities_company_id_id_ticker",
        "CREATE UNIQUE INDEX uq_securities_company_id_id_ticker ON dayu_platform.securities USING btree "
        "(company_id, id, ticker)",
    ),
)

# 此集合核对 CHECK 名称，表达式由单独的目录预期核对。
