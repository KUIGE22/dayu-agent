-- Exact bounded excerpts from the frozen corrective-v2 packet.

-- Source 14-complete-fixed-callees.sql SHA256 2c0023e21a3caed36c39392e4b5bcec4477a1916bff7ec03de1c04c305076a21

-- quote_pg_retained_canonical_string_v1 SHA256 47b7263fe9eadadd049eab41e155114e132f942f08e12b0a8d789ab175cd3884
CREATE FUNCTION dayu_platform.quote_pg_retained_canonical_string_v1(p_value text)
RETURNS text
LANGUAGE plpgsql
IMMUTABLE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL SAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $retained_bytes_v1$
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
$retained_bytes_v1$;

-- encode_pg_retained_json_value_v1 SHA256 cc12632395d1e835670588073e4e8c9b4b295177b59387203da9629290b4ba9c
CREATE FUNCTION dayu_platform.encode_pg_retained_json_value_v1(p_value json,p_depth integer)
RETURNS bytea LANGUAGE plpgsql IMMUTABLE CALLED ON NULL INPUT SECURITY DEFINER PARALLEL SAFE
SET search_path=pg_catalog,dayu_platform SET row_security=on
AS $rr$
DECLARE
  v_kind text; v_result bytea; v_piece bytea; v_item json; v_key text;
  v_seen text[] := ARRAY[]::text[]; v_separator bytea := ''::bytea;
  v_text text; v_number text;
BEGIN
  -- 参数为已解析的完整值及私有递归深度；返回P03原canonical bytes，异常仅完整拒绝。
  IF p_value IS NULL OR p_depth IS NULL OR p_depth<1 THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='PG_RETAINED_RESOURCE_CLOSURE_INVALID';
  END IF;
  IF p_depth>128 THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='PG_RETAINED_RESOURCE_LIMIT_EXCEEDED'; END IF;
  v_kind:=pg_catalog.json_typeof(p_value);
  IF v_kind='object' THEN
    v_result:=pg_catalog.convert_to('{','UTF8');
    FOR v_key,v_item IN SELECT key,value FROM pg_catalog.json_each(p_value) ORDER BY pg_catalog.convert_to(key,'UTF8') LOOP
      IF v_key=ANY(v_seen) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='PG_RETAINED_RESOURCE_CLOSURE_INVALID'; END IF;
      v_seen:=pg_catalog.array_append(v_seen,v_key);
      v_piece:=v_separator||pg_catalog.convert_to(dayu_platform.quote_pg_retained_canonical_string_v1(v_key)||':','UTF8')
          ||dayu_platform.encode_pg_retained_json_value_v1(v_item,p_depth+1);
      IF pg_catalog.octet_length(v_piece)>402653184-pg_catalog.octet_length(v_result)-1 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='PG_RETAINED_RESOURCE_LIMIT_EXCEEDED';
      END IF;
      v_result:=v_result||v_piece;v_separator:=pg_catalog.convert_to(',','UTF8');
    END LOOP;
    RETURN v_result||pg_catalog.convert_to('}','UTF8');
  ELSIF v_kind='array' THEN
    v_result:=pg_catalog.convert_to('[','UTF8');
    FOR v_item IN SELECT value FROM pg_catalog.json_array_elements(p_value) LOOP
      v_piece:=v_separator||dayu_platform.encode_pg_retained_json_value_v1(v_item,p_depth+1);
      IF pg_catalog.octet_length(v_piece)>402653184-pg_catalog.octet_length(v_result)-1 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='PG_RETAINED_RESOURCE_LIMIT_EXCEEDED';
      END IF;
      v_result:=v_result||v_piece;v_separator:=pg_catalog.convert_to(',','UTF8');
    END LOOP;
    RETURN v_result||pg_catalog.convert_to(']','UTF8');
  ELSIF v_kind='string' THEN
    v_text:=p_value#>>ARRAY[]::text[];
    RETURN pg_catalog.convert_to(dayu_platform.quote_pg_retained_canonical_string_v1(v_text),'UTF8');
  ELSIF v_kind='number' THEN
    v_number:=p_value::text;
    IF (v_number COLLATE "C" ~ '^(0|-[1-9][0-9]{0,37}|[1-9][0-9]{0,37})$') IS NOT TRUE THEN
      RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='PG_RETAINED_RESOURCE_CLOSURE_INVALID';
    END IF;
    RETURN pg_catalog.convert_to(v_number,'UTF8');
  ELSIF v_kind IN ('boolean','null') THEN
    RETURN pg_catalog.convert_to(p_value::text,'UTF8');
  END IF;
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='PG_RETAINED_RESOURCE_CLOSURE_INVALID';
END;
$rr$;

-- knowledge_text_json_v1 SHA256 4d9cae33a9adb09dee4d64c050eb70d3c3917cd4b306f4b5bf2f9c2d90367363
CREATE FUNCTION dayu_platform.knowledge_text_json_v1(p_value text)
RETURNS text
LANGUAGE plpgsql
IMMUTABLE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $kh_knowledge_text_json_v1$DECLARE
    v_result text := pg_catalog.chr(34);
    v_char text;
    v_code integer;
    v_index integer;
BEGIN
    -- 参数：唯一原文字符串，NULL保持JSON null；不接收字段/域/关系选择器。
    -- 返回：采用合同的精确JSON string token，无规范化、无LF尾。
    -- 异常：data_exception固定22003；其它原生错误透传；合法text不含surrogate或U+0000。
    IF p_value IS NULL THEN RETURN 'null'; END IF;
    FOR v_index IN 1..pg_catalog.char_length(p_value) LOOP
        v_char := pg_catalog.substr(p_value, v_index, 1);
        v_code := pg_catalog.ascii(v_char);
        CASE v_code
            WHEN 34 THEN v_result := v_result || pg_catalog.chr(92) || pg_catalog.chr(34);
            WHEN 92 THEN v_result := v_result || pg_catalog.chr(92) || pg_catalog.chr(92);
            WHEN 8 THEN v_result := v_result || pg_catalog.chr(92) || 'b';
            WHEN 12 THEN v_result := v_result || pg_catalog.chr(92) || 'f';
            WHEN 10 THEN v_result := v_result || pg_catalog.chr(92) || 'n';
            WHEN 13 THEN v_result := v_result || pg_catalog.chr(92) || 'r';
            WHEN 9 THEN v_result := v_result || pg_catalog.chr(92) || 't';
            ELSE
                IF v_code < 32 THEN
                    v_result := v_result || pg_catalog.chr(92) || 'u00' || pg_catalog.lpad(pg_catalog.to_hex(v_code), 2, '0');
                ELSE
                    v_result := v_result || v_char;
                END IF;
        END CASE;
    END LOOP;
    RETURN v_result || pg_catalog.chr(34);
EXCEPTION WHEN data_exception THEN
    RAISE EXCEPTION USING ERRCODE = '22003', MESSAGE = 'KNOWLEDGE_HASH_PRIMITIVE_INVALID';
END;$kh_knowledge_text_json_v1$;

-- knowledge_int8_json_v1 SHA256 587f9001a9b84d91d1cb1cf1cb587091d796743f7b382f9b38388edfdfba9605
CREATE FUNCTION dayu_platform.knowledge_int8_json_v1(p_value bigint)
RETURNS text
LANGUAGE plpgsql
IMMUTABLE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $kh_knowledge_int8_json_v1$BEGIN
    -- 参数：原生有符号整数；不经float，不缩窄原类型值域。
    -- 返回：规范JSON整数或NULL token。
    -- 异常：SQL data_exception固定22003。
    IF p_value IS NULL THEN RETURN 'null'; END IF;
    RETURN p_value::text;
EXCEPTION WHEN data_exception THEN
    RAISE EXCEPTION USING ERRCODE = '22003', MESSAGE = 'KNOWLEDGE_HASH_PRIMITIVE_INVALID';
END;$kh_knowledge_int8_json_v1$;

-- knowledge_bpchar_json_v1 SHA256 5a05fe385a44b3b4a12b11948b2bc06b52b2f4f89104b798df01ac62fc4bf687
CREATE FUNCTION dayu_platform.knowledge_bpchar_json_v1(p_value bpchar)
RETURNS text
LANGUAGE plpgsql
IMMUTABLE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $kh_knowledge_bpchar_json_v1$BEGIN
    -- 参数：原生bpchar存储值，保留全部padding。
    -- 返回：不经bpchar到text裁剪的JSON token；NULL仍为null。
    -- 异常：UTF8转换data_exception固定22003；没有补值或trim分支。
    RETURN dayu_platform.knowledge_text_json_v1(pg_catalog.convert_from(pg_catalog.bpcharsend(p_value), 'UTF8'));
EXCEPTION WHEN data_exception THEN
    RAISE EXCEPTION USING ERRCODE = '22003', MESSAGE = 'KNOWLEDGE_HASH_PRIMITIVE_INVALID';
END;$kh_knowledge_bpchar_json_v1$;

-- knowledge_timestamp_json_v1 SHA256 9ad2b10a4d6239951a0292ff75ea530923e15a6cc89d1bf9fe462e63bcabfb39
CREATE FUNCTION dayu_platform.knowledge_timestamp_json_v1(p_value timestamptz)
RETURNS text
LANGUAGE plpgsql
IMMUTABLE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $kh_knowledge_timestamp_json_v1$DECLARE
    v_bytes bytea;
    v_unsigned numeric := 0;
    v_signed numeric;
    v_index integer;
BEGIN
    -- 参数：原生timestamptz，包括其原生有限范围与两个infinity；NULL保持null。
    -- 返回：PG epoch微秒的规范十进制字符串或精确infinity标签。
    -- 异常：原生发送data_exception固定22003；不经timezone/locale/dateformat/float。
    IF p_value IS NULL THEN RETURN 'null'; END IF;
    v_bytes := pg_catalog.timestamptz_send(p_value);
    FOR v_index IN 0..7 LOOP
        v_unsigned := v_unsigned * 256 + pg_catalog.get_byte(v_bytes, v_index);
    END LOOP;
    v_signed := v_unsigned;
    IF pg_catalog.get_byte(v_bytes, 0) >= 128 THEN
        v_signed := v_unsigned - 18446744073709551616::numeric;
    END IF;
    IF v_signed = 9223372036854775807::numeric THEN
        RETURN dayu_platform.knowledge_text_json_v1('infinity');
    ELSIF v_signed = -9223372036854775808::numeric THEN
        RETURN dayu_platform.knowledge_text_json_v1('-infinity');
    END IF;
    RETURN dayu_platform.knowledge_text_json_v1(v_signed::text);
EXCEPTION WHEN data_exception THEN
    RAISE EXCEPTION USING ERRCODE = '22003', MESSAGE = 'KNOWLEDGE_HASH_PRIMITIVE_INVALID';
END;$kh_knowledge_timestamp_json_v1$;

-- Source 01-new-fixed-primitives.sql SHA256 528f2d35c2b9bf10b44195321c3156d82e4736b4936cfc39d5a4d5d95df3c701

-- _economic_hash_v1_internal SHA256 8d8229f271d56e84d4d6b23e8a9e2621c1fcc72e9acc84333986aa7748121445
CREATE FUNCTION dayu_platform._economic_hash_v1_internal(p_domain text,p_bytes bytea)
RETURNS char(64)
LANGUAGE plpgsql IMMUTABLE CALLED ON NULL INPUT SECURITY DEFINER PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform SET row_security=on SET TimeZone='UTC' AS $new$
BEGIN
 IF p_domain IS NULL OR p_domain='' OR p_bytes IS NULL OR pg_catalog.strpos(p_domain,pg_catalog.chr(10))>0 THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ECONOMIC_BYTES_INVALID'; END IF;
 RETURN pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p_domain,'UTF8')||pg_catalog.decode('00','hex')||p_bytes),'hex')::char(64);
END;
$new$;
ALTER FUNCTION dayu_platform._economic_hash_v1_internal(text,bytea) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._economic_hash_v1_internal(text,bytea) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- _economic_uuid_v1_internal SHA256 614dfd1606b6ab6f1553be7f3ba83300484398abecab1dafc4640a6fc704230b
CREATE FUNCTION dayu_platform._economic_uuid_v1_internal(p_seed bytea)
RETURNS uuid
LANGUAGE plpgsql IMMUTABLE CALLED ON NULL INPUT SECURITY DEFINER PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform SET row_security=on SET TimeZone='UTC' AS $new$
DECLARE d bytea; h text COLLATE pg_catalog."C";
BEGIN
 IF p_seed IS NULL THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='ECONOMIC_ID_INVALID'; END IF;
 d:=pg_catalog.substring(pg_catalog.sha256(pg_catalog.convert_to('DAYU_ECONOMIC_UUID8_V1','UTF8')||pg_catalog.decode('00','hex')||p_seed),1,16);
 d:=pg_catalog.set_byte(d,6,(pg_catalog.get_byte(d,6)&15)|128);d:=pg_catalog.set_byte(d,8,(pg_catalog.get_byte(d,8)&63)|128);h:=pg_catalog.encode(d,'hex');
 RETURN (pg_catalog.substr(h,1,8)||'-'||pg_catalog.substr(h,9,4)||'-'||pg_catalog.substr(h,13,4)||'-'||pg_catalog.substr(h,17,4)||'-'||pg_catalog.substr(h,21,12))::uuid;
END;
$new$;
ALTER FUNCTION dayu_platform._economic_uuid_v1_internal(bytea) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._economic_uuid_v1_internal(bytea) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- Source 02-new-fixed-row-codecs.sql SHA256 2bad4182f5e165662a344c80530f8fd2d78518682e47ce49b467ec78e36b0c46

-- _economic_q074_hash_json_v1_internal SHA256 0ebdaf782d043a3d0a1d2ae6420dbe8391e863d428a30e58dbadfe73cfe620ab
CREATE FUNCTION dayu_platform._economic_q074_hash_json_v1_internal(p_row dayu_platform.shadow_projection_receipts)
RETURNS text
LANGUAGE plpgsql IMMUTABLE CALLED ON NULL INPUT SECURITY DEFINER PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform SET row_security=on SET TimeZone='UTC' AS $new$
BEGIN
 RETURN '[' ||
'{"name":"tenant_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.tenant_id::text) || '}' || ',' ||
'{"name":"experiment_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.experiment_id::text) || '}' || ',' ||
'{"name":"experiment_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.experiment_version) || '}' || ',' ||
'{"name":"experiment_config_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.experiment_config_sha256) || '}' || ',' ||
'{"name":"arm_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.arm_id::text) || '}' || ',' ||
'{"name":"arm_code","sql_type":"varchar(2)","value":' || dayu_platform.knowledge_text_json_v1(p_row.arm_code::text) || '}' || ',' ||
'{"name":"portfolio_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.portfolio_id::text) || '}' || ',' ||
'{"name":"portfolio_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.portfolio_version) || '}' || ',' ||
'{"name":"portfolio_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.portfolio_sha256) || '}' || ',' ||
'{"name":"projection_receipt_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.projection_receipt_id::text) || '}' || ',' ||
'{"name":"projection_receipt_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.projection_receipt_version) || '}' || ',' ||
'{"name":"subject_kind","sql_type":"varchar(16)","value":' || dayu_platform.knowledge_text_json_v1(p_row.subject_kind::text) || '}' || ',' ||
'{"name":"economic_operation_key_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.economic_operation_key_sha256) || '}' || ',' ||
'{"name":"economic_commit_ordinal","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.economic_commit_ordinal) || '}' || ',' ||
'{"name":"economic_manifest_root_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.economic_manifest_root_sha256) || '}' || ',' ||
'{"name":"economic_commit_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.economic_commit_sha256) || '}' || ',' ||
'{"name":"authority_commit_ordinal","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.authority_commit_ordinal) || '}' || ',' ||
'{"name":"authority_manifest_root_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.authority_manifest_root_sha256) || '}' || ',' ||
'{"name":"authority_commit_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.authority_commit_sha256) || '}' || ',' ||
'{"name":"prior_commit_ordinal","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.prior_commit_ordinal) || '}' || ',' ||
'{"name":"prior_manifest_root_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.prior_manifest_root_sha256) || '}' || ',' ||
'{"name":"prior_commit_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.prior_commit_sha256) || '}' || ',' ||
'{"name":"economic_operation_kind","sql_type":"varchar(32)","value":' || dayu_platform.knowledge_text_json_v1(p_row.economic_operation_kind::text) || '}' || ',' ||
'{"name":"economic_business_manifest_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.economic_business_manifest_sha256) || '}' || ',' ||
'{"name":"observed_row_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.observed_row_version) || '}' || ',' ||
'{"name":"observed_projection_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.observed_projection_sha256) || '}' || ',' ||
'{"name":"lot_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.lot_id::text) || '}' || ',' ||
'{"name":"lot_security_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.lot_security_id::text) || '}' || ',' ||
'{"name":"lot_creation_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.lot_creation_sha256) || '}' || ',' ||
'{"name":"reservation_decision_batch_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.reservation_decision_batch_id::text) || '}' || ',' ||
'{"name":"reservation_decision_batch_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.reservation_decision_batch_version) || '}' || ',' ||
'{"name":"reservation_decision_batch_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.reservation_decision_batch_sha256) || '}' || ',' ||
'{"name":"reservation_unit_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.reservation_unit_id::text) || '}' || ',' ||
'{"name":"reservation_unit_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_row.reservation_unit_version) || '}' || ',' ||
'{"name":"reservation_unit_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.reservation_unit_sha256) || '}' || ',' ||
'{"name":"reservation_candidate_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.reservation_candidate_id::text) || '}' || ',' ||
'{"name":"reservation_security_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.reservation_security_id::text) || '}' || ',' ||
'{"name":"reservation_execution_window_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.reservation_execution_window_id::text) || '}' || ',' ||
'{"name":"reservation_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.reservation_id::text) || '}' || ',' ||
'{"name":"reservation_effect_key_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.reservation_effect_key_sha256) || '}' || ',' ||
'{"name":"reservation_purpose","sql_type":"varchar(32)","value":' || dayu_platform.knowledge_text_json_v1(p_row.reservation_purpose::text) || '}' || ',' ||
'{"name":"reservation_resource_kind","sql_type":"varchar(8)","value":' || dayu_platform.knowledge_text_json_v1(p_row.reservation_resource_kind::text) || '}' || ',' ||
'{"name":"reservation_cash_account_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.reservation_cash_account_id::text) || '}' || ',' ||
'{"name":"reservation_cash_currency","sql_type":"char(3)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.reservation_cash_currency) || '}' || ',' ||
'{"name":"reservation_position_lot_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.reservation_position_lot_id::text) || '}' || ',' ||
'{"name":"reservation_position_security_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_row.reservation_position_security_id::text) || '}' || ',' ||
'{"name":"reservation_position_lot_creation_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.reservation_position_lot_creation_sha256) || '}' || ',' ||
'{"name":"reservation_resource_identity_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.reservation_resource_identity_sha256) || '}' || ',' ||
'{"name":"reservation_creation_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_row.reservation_creation_sha256) || '}' || ',' ||
'{"name":"observed_at","sql_type":"timestamptz","value":' || dayu_platform.knowledge_timestamp_json_v1(p_row.observed_at) || '}' || ',' ||
'{"name":"created_at","sql_type":"timestamptz","value":' || dayu_platform.knowledge_timestamp_json_v1(p_row.created_at) || '}' || ']';
END;
$new$;
ALTER FUNCTION dayu_platform._economic_q074_hash_json_v1_internal(dayu_platform.shadow_projection_receipts) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._economic_q074_hash_json_v1_internal(dayu_platform.shadow_projection_receipts) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
