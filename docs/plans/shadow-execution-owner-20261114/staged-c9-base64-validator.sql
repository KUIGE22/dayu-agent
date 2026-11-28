-- 仅在隔离 C9 TRACE 候选内生效。原生 Base64 只有 ASCII，规范编码无需逐字符执行 JSON 转义。
DO $verify$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_proc p
        WHERE p.oid=to_regprocedure('dayu_platform.c9_validate_bytea_json_v1(json)')
          AND p.proowner='dayu_platform_function_owner'::regrole
          AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=
              '8e8ccbdd80a573bdb7dc395f184f0a7e5a52907ea7d9f7a14d7b12130bf0231b'
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_proc p
        WHERE p.oid=to_regprocedure('dayu_platform.knowledge_bytea_json_v1(bytea)')
          AND p.proowner='dayu_platform_function_owner'::regrole
          AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=
              '3811fd67e4f5418cc71b1ffaf4920b4614cfebc07ee3d26af9f5a3d5aebfe567'
    ) THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_C9_BASE64_SOURCE_INVALID'; END IF;
END;
$verify$;

CREATE OR REPLACE FUNCTION dayu_platform.c9_validate_bytea_json_v1(p_value json) RETURNS text
LANGUAGE plpgsql IMMUTABLE CALLED ON NULL INPUT SECURITY DEFINER PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    value_text text COLLATE pg_catalog."C";
    canonical text COLLATE pg_catalog."C";
    invalid constant text:='C9_NATIVE_CODEC_INVALID';
BEGIN
    IF p_value IS NULL THEN RAISE EXCEPTION USING ERRCODE='22003',MESSAGE=invalid; END IF;
    IF json_typeof(p_value)='null' THEN RETURN 'null'; END IF;
    IF json_typeof(p_value)<>'string' THEN RAISE EXCEPTION USING ERRCODE='22003',MESSAGE=invalid; END IF;
    value_text:=p_value #>> '{}';
    canonical:=replace(replace(encode(decode(value_text,'base64'),'base64'),chr(10),''),chr(13),'');
    IF value_text IS DISTINCT FROM canonical THEN RAISE EXCEPTION USING ERRCODE='22003',MESSAGE=invalid; END IF;
    RETURN chr(34)||canonical||chr(34);
EXCEPTION WHEN data_exception THEN
    RAISE EXCEPTION USING ERRCODE='22003',MESSAGE=invalid;
END;
$body$;
