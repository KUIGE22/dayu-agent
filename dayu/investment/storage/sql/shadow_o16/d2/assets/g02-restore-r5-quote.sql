DO $preflight$
DECLARE original pg_catalog.pg_proc%ROWTYPE; restored pg_catalog.pg_proc%ROWTYPE; definition text;
        predecessor text := $d2_restore$
DECLARE
  v_output pg_catalog.text := '"';
  v_escape pg_catalog.text := pg_catalog.chr(92);
  v_character pg_catalog.text;
  v_piece pg_catalog.text;
  v_code pg_catalog.int4;
  v_index pg_catalog.int4 := 1;
  v_length pg_catalog.int4;
  v_encoded_length pg_catalog.int8 := 2;
BEGIN
  -- 固定P03 JSON string原语；不是schema/path/domain或任意SQL选择器。
  IF p_value IS NULL THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'PG_RETAINED_RESOURCE_CLOSURE_INVALID';
  END IF;
  IF pg_catalog.octet_length(p_value) > 402653184 THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'PG_RETAINED_RESOURCE_LIMIT_EXCEEDED';
  END IF;
  IF p_value IS NOT NFC NORMALIZED THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'PG_RETAINED_RESOURCE_CLOSURE_INVALID';
  END IF;
  v_length := pg_catalog.char_length(p_value);
  WHILE v_index <= v_length LOOP
    v_character := pg_catalog.substr(p_value, v_index, 1);
    v_code := pg_catalog.ascii(v_character);
    IF v_code = 0 OR v_code BETWEEN 55296 AND 57343 THEN
      RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'PG_RETAINED_RESOURCE_CLOSURE_INVALID';
    END IF;
    IF v_character = '"' OR v_character = v_escape THEN
      v_piece := v_escape || v_character;
    ELSIF v_code = 8 THEN v_piece := v_escape || 'b';
    ELSIF v_code = 9 THEN v_piece := v_escape || 't';
    ELSIF v_code = 10 THEN v_piece := v_escape || 'n';
    ELSIF v_code = 12 THEN v_piece := v_escape || 'f';
    ELSIF v_code = 13 THEN v_piece := v_escape || 'r';
    ELSIF v_code < 32 THEN
      v_piece := v_escape || 'u00'
        || pg_catalog.substr('0123456789abcdef', v_code / 16 + 1, 1)
        || pg_catalog.substr('0123456789abcdef', v_code % 16 + 1, 1);
    ELSE
      v_piece := v_character;
    END IF;
    IF pg_catalog.octet_length(pg_catalog.convert_to(v_piece, 'UTF8')) > 402653184 - v_encoded_length THEN
      RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'PG_RETAINED_RESOURCE_LIMIT_EXCEEDED';
    END IF;
    v_encoded_length := v_encoded_length + pg_catalog.octet_length(pg_catalog.convert_to(v_piece, 'UTF8'));
    v_output := v_output || v_piece;
    v_index := v_index + 1;
  END LOOP;
  RETURN v_output || '"';
END;
$d2_restore$;
        routine_oid oid := pg_catalog.to_regprocedure('dayu_platform.quote_pg_retained_canonical_string_v1(text)');
        error constant text := 'O16_D2_PREFLIGHT_QUOTE_PREDECESSOR';
BEGIN
    SELECT p.* INTO STRICT original FROM pg_catalog.pg_proc p WHERE p.oid=routine_oid;
    definition:=pg_catalog.pg_get_functiondef(routine_oid);
    IF CURRENT_USER<>SESSION_USER OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR original.proowner<>'dayu_platform_function_owner'::pg_catalog.regrole OR NOT original.prosecdef
       OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(original.prosrc,'UTF8')),'hex')<>'6cd84d32f63f15f9f1961e415b74990a35c27b31fd3a6a1f44cd4d36be06b4f3'
       OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(predecessor,'UTF8')),'hex')<>'6bc7fa610565948c489f0c37139fef2151396cfb7e91e80cac39323ccfc0d86b'
       OR pg_catalog.length(definition)-pg_catalog.length(pg_catalog.replace(definition,original.prosrc,''))<>pg_catalog.length(original.prosrc)
       THEN RAISE EXCEPTION USING ERRCODE='55000', MESSAGE=error;
    END IF;
    EXECUTE pg_catalog.replace(definition,original.prosrc,predecessor);
    SELECT p.* INTO STRICT restored FROM pg_catalog.pg_proc p WHERE p.oid=routine_oid;
    IF restored.prosrc IS DISTINCT FROM predecessor
        OR (pg_catalog.to_jsonb(restored)-'prosrc') IS DISTINCT FROM (pg_catalog.to_jsonb(original)-'prosrc')
        THEN RAISE EXCEPTION USING ERRCODE='55000', MESSAGE=error;
    END IF;
END
$preflight$;
