-- 固定引用codec与会话准入；不把对象构造或本地配置当权限。
CREATE FUNCTION dayu_shadow_execution._request_payload_v1(p_request uuid,p_proposal uuid,p_version bigint,p_sha character)
 RETURNS bytea LANGUAGE plpgsql SECURITY DEFINER VOLATILE CALLED ON NULL INPUT
 SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform SET TimeZone='UTC' SET row_security=on AS $fn$
DECLARE h text;
BEGIN
 IF p_request IS NULL OR p_proposal IS NULL OR p_request='00000000-0000-0000-0000-000000000000'::uuid
 OR p_proposal='00000000-0000-0000-0000-000000000000'::uuid OR p_version IS NULL OR p_version<=0 OR p_sha IS NULL THEN
  RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='SHADOW_EXECUTION_INPUT_INVALID';END IF;
 h:=pg_catalog.convert_from(pg_catalog.bpcharsend(p_sha),'UTF8');
 IF pg_catalog.octet_length(pg_catalog.bpcharsend(p_sha))<>64 OR h COLLATE "C" !~ '^[0-9a-f]{64}$' THEN
  RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='SHADOW_EXECUTION_INPUT_INVALID';END IF;
 RETURN pg_catalog.convert_to('{"proposal_id":"'||p_proposal::text||'","proposal_sha256":"'||h||'","proposal_version":'||p_version::text||',"request_id":"'||p_request::text||'","schema_version":1}','UTF8');
END;
$fn$;
CREATE FUNCTION dayu_shadow_execution._source_refs_sha256_v1(p_proposal uuid,p_version bigint,p_sha character)
 RETURNS character(64) LANGUAGE plpgsql SECURITY DEFINER VOLATILE CALLED ON NULL INPUT
 SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform SET row_security=on SET TimeZone='UTC' AS $fn$
DECLARE h text;b bytea;
BEGIN
 PERFORM dayu_shadow_execution._request_payload_v1(p_proposal,p_proposal,p_version,p_sha);
 h:=pg_catalog.convert_from(pg_catalog.bpcharsend(p_sha),'UTF8');
 b:=pg_catalog.convert_to('{"proposal_id":"'||p_proposal::text||'","proposal_sha256":"'||h||'","proposal_version":'||p_version::text||'}','UTF8');
 RETURN pg_catalog.encode(pg_catalog.sha256(b),'hex')::character(64);
END;
$fn$;
CREATE FUNCTION dayu_shadow_execution._request_lock_key_v1(p_tenant uuid,p_request uuid)
 RETURNS bigint LANGUAGE plpgsql SECURITY INVOKER IMMUTABLE CALLED ON NULL INPUT
 SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform SET row_security=on SET TimeZone='UTC' AS $fn$
DECLARE b bytea;
BEGIN
 IF p_tenant IS NULL OR p_request IS NULL THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='SHADOW_EXECUTION_INPUT_INVALID';END IF;
 b:=pg_catalog.convert_to('DAYU_SHADOW_REQUEST_LOCK_V1','UTF8')||pg_catalog.decode('00','hex')||pg_catalog.convert_to(p_tenant::text,'UTF8')||pg_catalog.decode('00','hex')||pg_catalog.convert_to(p_request::text,'UTF8');
 RETURN ('x'||pg_catalog.substr(pg_catalog.encode(pg_catalog.sha256(b),'hex'),1,16))::bit(64)::bigint;
END;
$fn$;
CREATE FUNCTION dayu_shadow_execution._assert_application_v1(p_tenant uuid) RETURNS void
 LANGUAGE plpgsql SECURITY DEFINER VOLATILE CALLED ON NULL INPUT
 SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform SET row_security=on SET TimeZone='UTC' AS $fn$
DECLARE r record;
BEGIN
 SELECT rolsuper,rolbypassrls INTO STRICT r FROM pg_catalog.pg_roles WHERE rolname=SESSION_USER;
 IF p_tenant IS NULL OR p_tenant='00000000-0000-0000-0000-000000000000'::uuid
 OR SESSION_USER='dayu_platform_function_owner' OR r.rolsuper OR r.rolbypassrls
 OR NOT pg_catalog.pg_has_role(SESSION_USER,'dayu_platform_app','MEMBER')
 OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'dayu_platform_app'
 OR pg_catalog.current_setting('transaction_isolation')<>'read committed'
 OR NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid IS DISTINCT FROM p_tenant THEN
  RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';END IF;
EXCEPTION WHEN invalid_text_representation THEN
 RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
END;
$fn$;
CREATE FUNCTION dayu_shadow_execution._bearer_hash_v1(p_raw bytea) RETURNS character(64)
 LANGUAGE plpgsql SECURITY DEFINER VOLATILE CALLED ON NULL INPUT SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform SET row_security=on SET TimeZone='UTC' AS $fn$
DECLARE s text;b bytea;ok boolean:=false;
BEGIN
 BEGIN
  IF p_raw IS NOT NULL AND pg_catalog.octet_length(p_raw)=43 THEN
   s:=pg_catalog.convert_from(p_raw,'UTF8');
   IF s COLLATE "C" ~ '^[A-Za-z0-9_-]{43}$' THEN
    b:=pg_catalog.decode(pg_catalog.translate(s,'-_','+/')||'=','base64');
    ok:=pg_catalog.octet_length(b)=32 AND pg_catalog.translate(pg_catalog.rtrim(pg_catalog.encode(b,'base64'),'='),'+/','-_')=s;
   END IF;
  END IF;
 EXCEPTION WHEN data_exception THEN ok:=false;
 END;
 IF NOT ok THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';END IF;
 -- 与既有S31相同：hash原43个ASCII字节，绝不hash解码后的32字节。
 RETURN pg_catalog.encode(pg_catalog.sha256(p_raw),'hex')::character(64);
END;
$fn$;
