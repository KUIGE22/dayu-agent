-- D.2 只为已绑定 APP 开放原经济写入。原 SELECT、行锁和保护例程由前驱装配提供。
CREATE FUNCTION dayu_shadow_o16._require_d2_economic_writer_v1(p_tenant uuid)
RETURNS boolean LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on AS $body$
BEGIN
    IF current_user <> 'dayu_platform_function_owner'
       OR current_setting('role') IS DISTINCT FROM 'dayu_platform_app'
       OR current_setting('app.tenant_id',true) IS DISTINCT FROM p_tenant::text
       OR current_setting('transaction_isolation') IS DISTINCT FROM 'read committed'
       OR NOT EXISTS (
           SELECT FROM dayu_shadow_o16.d2_installations_v1 AS installed
           JOIN pg_catalog.pg_roles AS login
                ON (login.oid,login.rolname)=(installed.app_login_oid,installed.app_login_name)
           WHERE installed.tenant_id=p_tenant AND login.rolname=session_user AND login.rolcanlogin
             AND NOT (login.rolinherit OR login.rolsuper OR login.rolbypassrls OR login.rolreplication
                      OR login.rolcreaterole OR login.rolcreatedb)
             AND (
                 SELECT count(*)=1 AND bool_and(
                     membership.roleid='dayu_platform_app'::regrole
                     AND membership.set_option AND NOT (membership.inherit_option OR membership.admin_option))
                 FROM pg_catalog.pg_auth_members AS membership
                 WHERE membership.member=login.oid
             )
       ) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;

    -- 与管理员的非键状态 UPDATE 串行。同一租户在当前经济事务结束前保持有效。
    PERFORM 1 FROM dayu_platform.organizations AS organization
    WHERE organization.id=p_tenant AND organization.status='active'
    FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    RETURN true;
END;
$body$;
ALTER FUNCTION dayu_shadow_o16._require_d2_economic_writer_v1(uuid) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._require_d2_economic_writer_v1(uuid) FROM PUBLIC;

-- 只有保存在本库的直属管理登录能改变已装租户的状态。
CREATE FUNCTION dayu_shadow_o16._guard_d2_organization_status_v1()
RETURNS trigger LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on AS $body$
DECLARE
    administrator_oid oid;
    administrator_name name;
BEGIN
    SELECT installed.admin_login_oid,installed.admin_login_name
      INTO administrator_oid,administrator_name
    FROM dayu_shadow_o16.d2_installations_v1 AS installed
    WHERE installed.tenant_id=OLD.id;
    IF NOT FOUND THEN
        RETURN NEW;
    END IF;

    IF NEW.id IS DISTINCT FROM OLD.id
       OR current_setting('role') IS DISTINCT FROM 'none'
       OR session_user IS DISTINCT FROM administrator_name
       OR NOT EXISTS (
           SELECT FROM pg_catalog.pg_roles AS administrator
           WHERE (administrator.oid,administrator.rolname)=(administrator_oid,administrator_name)
             AND administrator.rolcanlogin
       ) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_O16_D2_TENANT_STATUS_DENIED';
    END IF;
    RETURN NEW;
END;
$body$;
ALTER FUNCTION dayu_shadow_o16._guard_d2_organization_status_v1() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._guard_d2_organization_status_v1() FROM PUBLIC;

CREATE TRIGGER guard_d2_organization_status_v1
    BEFORE UPDATE ON dayu_platform.organizations
    FOR EACH ROW WHEN (OLD.status IS DISTINCT FROM NEW.status)
    EXECUTE FUNCTION dayu_shadow_o16._guard_d2_organization_status_v1();
ALTER TABLE dayu_platform.organizations ENABLE ALWAYS TRIGGER guard_d2_organization_status_v1;

-- 旧装配留过 Q15 时间列写权。原 Q15 CAS 仅更新 HEAD 三列和 row_version。
REVOKE UPDATE (created_at) ON dayu_platform.shadow_portfolios FROM dayu_platform_function_owner;
ALTER POLICY o16_opening_owner_lock_only_v1 ON dayu_platform.shadow_portfolios
    WITH CHECK (dayu_shadow_o16._require_d2_economic_writer_v1(tenant_id));
ALTER POLICY o16_opening_owner_lock_only_v1 ON dayu_platform.shadow_cash_accounts
    WITH CHECK (dayu_shadow_o16._require_d2_economic_writer_v1(tenant_id));
ALTER POLICY o16_opening_owner_lock_only_v1 ON dayu_platform.shadow_position_lots
    WITH CHECK (dayu_shadow_o16._require_d2_economic_writer_v1(tenant_id));

-- 原 BUY writer 使用 Q17 复合行的全部 56 个列。固定授权，不继承以后新增的列。
REVOKE INSERT ON dayu_platform.shadow_position_lots FROM dayu_platform_function_owner;
GRANT INSERT (
    tenant_id, experiment_id, experiment_version, experiment_config_sha256, arm_id, arm_code, portfolio_id,
    portfolio_version, portfolio_sha256, lot_id, security_id, acquired_market_date, creation_origin,
    created_decision_batch_id, created_decision_batch_version, created_decision_batch_sha256, created_unit_id,
    created_unit_version, created_unit_sha256, created_candidate_id, created_security_id, created_execution_window_id,
    created_effect_kind, created_effect_ordinal, created_effect_bundle_id, created_effect_bundle_version,
    created_effect_bundle_sha256, last_decision_batch_id, last_decision_batch_version, last_decision_batch_sha256,
    last_unit_id, last_unit_version, last_unit_sha256, last_candidate_id, last_security_id, last_execution_window_id,
    last_effect_kind, last_effect_ordinal, last_effect_bundle_id, last_effect_bundle_version, last_effect_bundle_sha256,
    creating_order_id, creating_order_version, creating_order_sha256, creating_fill_id, creating_fill_ordinal,
    creating_fill_sha256, quantity, settled_quantity, reserved_quantity, unit_cost_minor, currency, lot_creation_sha256,
    projection_sha256, row_version, created_at
) ON dayu_platform.shadow_position_lots TO dayu_platform_function_owner;
CREATE POLICY d2_economic_owner_insert_v1 ON dayu_platform.shadow_position_lots
    AS RESTRICTIVE FOR INSERT TO dayu_platform_function_owner
    WITH CHECK (dayu_shadow_o16._require_d2_economic_writer_v1(tenant_id));
