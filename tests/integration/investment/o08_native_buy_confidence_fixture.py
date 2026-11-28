"""在隔离原生 O08 BUY 测试中装配原 O39 审批和阈值校验。"""

from sqlalchemy import Connection

from tests.integration.investment import test_b0_calibration_confidence_policy as confidence
from tests.integration.investment import test_b0_calibration_interval_policy as intervals
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import o08_genesis8_coinstall as genesis

_INSTALL_VALIDATORS = "    IF EXISTS (\n        SELECT 1 FROM (VALUES\n"
_NATIVE_POLICY_VALIDATORS = """    IF EXISTS (
        SELECT 1 FROM (VALUES
            ('dayu_platform._check_staged_o08_full34_v1(json)',
             '9e53703a5ca8fc1a33a73136580ca55a91dd4a9e2d0b9675687e5f376d6e09c4',
             ARRAY['search_path=pg_catalog, pg_temp','row_security=on']),
            ('dayu_o08_policy_source._check_threshold_v1(json)',
             '2a449faaa6039fb24c0938b51cbb8a41656a24d5496ab412e32897cdb7cb5830',
             ARRAY['search_path=pg_catalog, pg_temp'])
        ) expected(signature,body_sha,configuration)
        LEFT JOIN pg_catalog.pg_proc p ON p.oid=pg_catalog.to_regprocedure(expected.signature)
        WHERE p.oid IS NULL OR p.proowner<>'dayu_platform_function_owner'::regrole
          OR p.prolang<>(SELECT oid FROM pg_catalog.pg_language WHERE lanname='plpgsql')
          OR p.provolatile<>'i' OR p.proparallel<>'u' OR p.prokind<>'f'
          OR p.prosecdef OR p.proisstrict OR p.proleakproof OR p.proretset
          OR p.pronargdefaults<>0 OR p.provariadic<>0 OR p.prorettype<>'void'::regtype
          OR p.proconfig IS DISTINCT FROM expected.configuration
          OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc,'UTF8')),'hex')
               IS DISTINCT FROM expected.body_sha
          OR NOT pg_catalog.has_function_privilege(p.proowner,p.oid,'EXECUTE')
          OR pg_catalog.has_function_privilege('dayu_platform_app',p.oid,'EXECUTE')
          OR pg_catalog.has_function_privilege('dayu_platform_audit',p.oid,'EXECUTE')
          OR pg_catalog.has_function_privilege('dayu_platform_system_executor',p.oid,'EXECUTE')
          OR pg_catalog.has_function_privilege('dayu_o08_policy_source_reviewer',p.oid,'EXECUTE')
          OR EXISTS (
              SELECT 1 FROM pg_catalog.aclexplode(coalesce(p.proacl,pg_catalog.acldefault('f',p.proowner))) acl
              WHERE acl.grantee<>p.proowner
          )
    ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='CALIBRATION_CONFIDENCE_Q09_VALIDATOR_UNAVAILABLE';
    END IF;
"""
_LEGACY_CLOSURE_SHA = "afb3a395db924a38530dab87d33e4768f3f0d259e73d9f9e4c1db08598241646"
_ORIGINAL_CLOSURE_SHA = "ab25b4a8d740d5862320bdecc227ac9b539aa5c538bb42f5e52fe22863bc8fbe"
_LEGACY_PARENT_SHA = "ab757d0b1eb3e30295d25661c45db1213f991852851603bc9fa9bfbcaa50247c"
_NATIVE_PARENT_SHA = "45ef24da69d835d86ef20ffdb7f9fb5d9971662d5341f6a724ebb985075c320e"


def install_native_confidence_partition(conn: Connection) -> None:
    """参数为已安装原生 O08 的隔离事务。装配原审批表与读取器，目录或摘要失配时拒绝。"""
    source = codec._pinned(confidence._SQL, confidence._PIN).decode()
    source = genesis._replace_once(source, _INSTALL_VALIDATORS, _NATIVE_POLICY_VALIDATORS + _INSTALL_VALIDATORS)
    source = genesis._replace_once(source, _LEGACY_CLOSURE_SHA, _ORIGINAL_CLOSURE_SHA)
    source = genesis._replace_once(
        source,
        "PERFORM dayu_platform._rr_t_executionpolicypayloadv1_416b918a(doc);",
        "PERFORM dayu_platform._check_staged_o08_full34_v1(doc);",
    )
    conn.exec_driver_sql(source, execution_options=archive._NO_PARAMETERS)


def install_native_calibration_interval(conn: Connection) -> None:
    """参数为同一隔离事务。区间审批继续校验准确 Q09，仅要求本组合的父读取器摘要。"""
    source = codec._pinned(intervals._SQL, intervals._PIN).decode()
    source = genesis._replace_once(source, _LEGACY_PARENT_SHA, _NATIVE_PARENT_SHA)
    conn.exec_driver_sql(source, execution_options=archive._NO_PARAMETERS)
