ALTER FUNCTION dayu_platform.guard_q009_storage_v1() OWNER TO dayu_platform_function_owner;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.guard_q009_storage_v1() FROM PUBLIC,dayu_platform_app,dayu_platform_audit;

CREATE TRIGGER tr_q009_storage_v1
BEFORE UPDATE OR DELETE ON dayu_platform.quant_policy_snapshots
FOR EACH ROW
EXECUTE FUNCTION dayu_platform.guard_q009_storage_v1();
