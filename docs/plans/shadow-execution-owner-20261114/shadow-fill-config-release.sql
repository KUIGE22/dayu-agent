-- 隔离 FILL 发布审批。部署管理员保有关系所有权，发布者不能读取或写入审批表。
DO $install$
BEGIN
    IF CURRENT_USER <> SESSION_USER
       OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (
           SELECT 1 FROM pg_catalog.pg_roles r WHERE r.rolname=SESSION_USER AND r.rolsuper
       ) THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='SHADOW_FILL_RELEASE_INSTALL_DENIED';
    END IF;
END;
$install$;

CREATE ROLE dayu_shadow_fill_publisher
    NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;

CREATE SCHEMA dayu_fill_source AUTHORIZATION CURRENT_USER;
REVOKE ALL ON SCHEMA dayu_fill_source
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
GRANT USAGE ON SCHEMA dayu_fill_source TO dayu_platform_function_owner;

CREATE TABLE dayu_fill_source.release_approvals_v1 (
    tenant_id uuid NOT NULL REFERENCES dayu_platform.organizations(id) ON DELETE RESTRICT,
    producer_rule_version bigint NOT NULL CHECK (producer_rule_version>0),
    config_version bigint NOT NULL CHECK (config_version>0),
    artifact_id uuid NOT NULL CHECK (artifact_id<>'00000000-0000-0000-0000-000000000000'::uuid),
    artifact_version bigint NOT NULL CHECK (artifact_version>0),
    config_body_sha256 char(64) NOT NULL CHECK (config_body_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'),
    config_hash char(64) NOT NULL CHECK (config_hash COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'),
    issuer_profile_sha256 char(64) NOT NULL CHECK (issuer_profile_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'),
    publisher_login name NOT NULL CHECK (publisher_login::text<>''),
    publisher_login_oid oid NOT NULL,
    PRIMARY KEY (tenant_id,producer_rule_version,config_version),
    UNIQUE (tenant_id,artifact_id,artifact_version)
);

ALTER TABLE dayu_fill_source.release_approvals_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_fill_source.release_approvals_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY release_approval_tenant_read ON dayu_fill_source.release_approvals_v1
FOR SELECT TO dayu_platform_function_owner
USING (tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid);

REVOKE ALL ON TABLE dayu_fill_source.release_approvals_v1
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,
     dayu_shadow_fill_publisher,dayu_platform_function_owner;
GRANT SELECT ON TABLE dayu_fill_source.release_approvals_v1 TO dayu_platform_function_owner;

CREATE FUNCTION dayu_fill_source._bind_release_approval_publisher_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog
AS $guard$
BEGIN
    -- 只记录当时的 LOGIN OID。发布入口再独立核对当前角色属性和成员权限。
    SELECT r.oid INTO NEW.publisher_login_oid
    FROM pg_catalog.pg_roles AS r WHERE r.rolname=NEW.publisher_login AND r.rolcanlogin;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SHADOW_FILL_RELEASE_PUBLISHER_INVALID';
    END IF;
    RETURN NEW;
END;
$guard$;
REVOKE ALL ON FUNCTION dayu_fill_source._bind_release_approval_publisher_v1()
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,
     dayu_shadow_fill_publisher,dayu_platform_function_owner;

CREATE FUNCTION dayu_fill_source._deny_release_approval_mutation_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog
AS $guard$
BEGIN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SHADOW_FILL_RELEASE_APPROVAL_IMMUTABLE';
END;
$guard$;
REVOKE ALL ON FUNCTION dayu_fill_source._deny_release_approval_mutation_v1()
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,
     dayu_shadow_fill_publisher,dayu_platform_function_owner;

CREATE TRIGGER release_approval_bind_publisher
BEFORE INSERT ON dayu_fill_source.release_approvals_v1
FOR EACH ROW EXECUTE FUNCTION dayu_fill_source._bind_release_approval_publisher_v1();
CREATE TRIGGER release_approval_deny_change
BEFORE UPDATE OR DELETE ON dayu_fill_source.release_approvals_v1
FOR EACH ROW EXECUTE FUNCTION dayu_fill_source._deny_release_approval_mutation_v1();
CREATE TRIGGER release_approval_deny_truncate
BEFORE TRUNCATE ON dayu_fill_source.release_approvals_v1
FOR EACH STATEMENT EXECUTE FUNCTION dayu_fill_source._deny_release_approval_mutation_v1();
ALTER TABLE dayu_fill_source.release_approvals_v1 ENABLE ALWAYS TRIGGER release_approval_bind_publisher;
ALTER TABLE dayu_fill_source.release_approvals_v1 ENABLE ALWAYS TRIGGER release_approval_deny_change;
ALTER TABLE dayu_fill_source.release_approvals_v1 ENABLE ALWAYS TRIGGER release_approval_deny_truncate;
