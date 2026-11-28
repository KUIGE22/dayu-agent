-- 原深度状态机及返回字节保持，循环前展开一次压缩输入。
DO $verify$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_proc p
        WHERE p.oid=to_regprocedure('dayu_platform.c9_document_depth_bytes_v1(bytea)')
          AND p.proowner='dayu_platform_function_owner'::regrole
          AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')='f3eaf6e9df6f15a39c074474f81c6a9821f8bda0b9567e194b6181c8da67a3df'
    ) THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_C9_DEPTH_SOURCE_INVALID'; END IF;
END;
$verify$;

CREATE OR REPLACE FUNCTION dayu_platform.c9_document_depth_bytes_v1(p_bytes bytea)
RETURNS bytea
LANGUAGE plpgsql
IMMUTABLE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
SET TimeZone = 'UTC'
AS $c9$-- 参数：固定原生值或本函数专用的封闭结构数据。
-- 返回：精确规范字节或其JSON片段，不授予来源或调用授权。
-- 异常：非法结构或原生边界拒绝；不补值、不截断。
DECLARE v_raw bytea; v_i integer; v_b integer; v_depth integer:=0; v_string boolean:=false; v_escape boolean:=false; BEGIN
IF p_bytes IS NULL OR pg_catalog.octet_length(p_bytes)>67108864 THEN RAISE EXCEPTION USING ERRCODE='22003',MESSAGE='C9_NATIVE_CODEC_INVALID'; END IF;
-- 在循环前一次展开 TOAST，避免逐字节重复解压。
v_raw:=pg_catalog.byteacat(p_bytes,pg_catalog.decode('','hex'));
FOR v_i IN 0..pg_catalog.octet_length(v_raw)-1 LOOP
v_b:=pg_catalog.get_byte(v_raw,v_i);
IF v_string THEN
IF v_escape THEN v_escape:=false; ELSIF v_b=92 THEN v_escape:=true; ELSIF v_b=34 THEN v_string:=false; END IF;
ELSIF v_b=34 THEN v_string:=true;
ELSIF v_b IN (91,123) THEN v_depth:=v_depth+1; IF v_depth>256 THEN RAISE EXCEPTION USING ERRCODE='22003',MESSAGE='C9_NATIVE_CODEC_INVALID'; END IF;
ELSIF v_b IN (93,125) THEN v_depth:=v_depth-1; IF v_depth<0 THEN RAISE EXCEPTION USING ERRCODE='22003',MESSAGE='C9_NATIVE_CODEC_INVALID'; END IF;
END IF; END LOOP;
IF v_depth<>0 OR v_string THEN RAISE EXCEPTION USING ERRCODE='22003',MESSAGE='C9_NATIVE_CODEC_INVALID'; END IF; RETURN p_bytes; END;$c9$;
