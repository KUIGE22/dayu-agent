-- 隔离 O16 首次开仓事务。专用发布角色只持有受租户 RLS 约束的写权限。
CREATE POLICY o16_baseline_q02_writer ON dayu_platform.quant_artifacts
FOR ALL TO dayu_o16_capture_writer USING (
    tenant_id::text=current_setting('app.tenant_id',true)
    AND (schema_name,schema_version,artifact_version,content_mode,media_type)
        =('investment.baseline-input-snapshot',1,1,'INLINE','application/json'))
WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true)
    AND (schema_name,schema_version,artifact_version,content_mode,media_type)
        =('investment.baseline-input-snapshot',1,1,'INLINE','application/json'));
CREATE POLICY o16_baseline_q22_writer ON dayu_platform.baseline_allocation_batches
FOR ALL TO dayu_o16_capture_writer USING (tenant_id::text=current_setting('app.tenant_id',true) AND arm_code IN ('Q0','A1','A2'))
WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true) AND arm_code IN ('Q0','A1','A2'));
CREATE POLICY o16_baseline_q23_writer ON dayu_platform.baseline_allocation_lines
FOR ALL TO dayu_o16_capture_writer USING (tenant_id::text=current_setting('app.tenant_id',true) AND arm_code IN ('Q0','A1','A2'))
WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true) AND arm_code IN ('Q0','A1','A2'));
GRANT SELECT,INSERT,UPDATE (state,row_version,sealed_at) ON dayu_platform.baseline_allocation_batches TO dayu_o16_capture_writer;
GRANT SELECT,INSERT ON dayu_platform.baseline_allocation_lines TO dayu_o16_capture_writer;
GRANT SELECT ON dayu_platform.baseline_allocation_batches,dayu_platform.baseline_allocation_lines TO dayu_platform_function_owner;

-- R20 首开仓单行的精确最大整手。费用按原 R19，价格带错误不当作现金不足。
CREATE FUNCTION dayu_platform._allocate_staged_o16_opening_v1(
    p_policy dayu_platform.quant_policy_snapshots,p_current numeric,p_target numeric,p_lot numeric,p_ref numeric,p_cash numeric,p_sellable numeric
) RETURNS TABLE (quantity numeric,required_cash numeric,hold_reason text)
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on AS $body$
DECLARE
    maximum constant numeric:=99999999999999999999999999999999999999;
    projection json;
    delta numeric:=p_target-p_current;
    direction text:=CASE WHEN delta<0 THEN 'SELL' ELSE 'BUY' END;
    upper_price numeric;
    low numeric:=0;
    high numeric;
    lots numeric;
    cost numeric;
    notional numeric;
    first_cost numeric;
BEGIN
    PERFORM dayu_platform.fee_m_json_v1(p_current);
    PERFORM dayu_platform.fee_m_json_v1(p_target);
    PERFORM dayu_platform.fee_m_json_v1(p_lot);
    PERFORM dayu_platform.fee_m_json_v1(p_ref);
    PERFORM dayu_platform.fee_m_json_v1(p_cash);
    PERFORM dayu_platform.fee_m_json_v1(p_sellable);
    IF p_lot<=0 THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_R20_INPUT_INVALID'; END IF;
    projection:=dayu_platform.fee_policy_projection_json_v1(p_policy)::json;
    high:=div(abs(delta),p_lot);
    quantity:=0;
    required_cash:=0;
    IF high=0 THEN
        hold_reason:=CASE WHEN p_target=p_current THEN 'UNCHANGED' ELSE 'LOT_ROUNDING' END;
        RETURN NEXT;
        RETURN;
    END IF;
    IF direction='SELL' THEN
        high:=least(high,div(p_sellable,p_lot));
        IF high=0 THEN
            hold_reason:='SETTLED_LIMIT';
            RETURN NEXT;
            RETURN;
        END IF;
    END IF;
    upper_price:=div(p_ref*(1000000+(projection->>'slippage_ppm')::numeric)+999999,1000000);
    PERFORM dayu_platform.fee_m_json_v1(upper_price);
    -- 价格与费用政策已完整验证；此处 23514 只可能来自候选量的 R19 溢出。
    WHILE low<high LOOP
        lots:=div(low+high+1,2);
        notional:=lots*p_lot*upper_price;
        cost:=NULL;
        IF notional<=maximum THEN
            BEGIN
                cost:=dayu_platform.fee_cumulative_v1(p_policy,direction,lots*p_lot,notional);
                IF direction='BUY' THEN cost:=cost+notional; END IF;
            EXCEPTION WHEN check_violation THEN
                IF SQLERRM<>'FEE_CHAIN_CONSTRAINT_VIOLATION' THEN RAISE; END IF;
            END;
        END IF;
        IF lots=1 THEN first_cost:=cost; END IF;
        IF cost IS NOT NULL AND cost<=p_cash THEN
            low:=lots;
            required_cash:=cost;
        ELSE
            high:=lots-1;
        END IF;
    END LOOP;
    quantity:=low*p_lot*sign(delta);
    IF quantity=0 THEN
        hold_reason:=CASE WHEN first_cost IS NULL OR first_cost>maximum THEN 'EXECUTION_VALUE_LIMIT' ELSE 'CASH_LIMIT' END;
    END IF;
    RETURN NEXT;
END;
$body$;
ALTER FUNCTION dayu_platform._allocate_staged_o16_opening_v1(dayu_platform.quant_policy_snapshots,numeric,numeric,numeric,numeric,numeric,numeric)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._allocate_staged_o16_opening_v1(dayu_platform.quant_policy_snapshots,numeric,numeric,numeric,numeric,numeric,numeric)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_platform._write_staged_o16_baseline_rows_v1(
    p_batch dayu_platform.baseline_allocation_batches,p_lines dayu_platform.baseline_allocation_lines[]
) RETURNS void LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on AS $body$
DECLARE
    draft dayu_platform.baseline_allocation_batches%ROWTYPE:=p_batch;
    stored dayu_platform.baseline_allocation_batches%ROWTYPE;
    planned dayu_platform.baseline_allocation_lines%ROWTYPE;
    line dayu_platform.baseline_allocation_lines%ROWTYPE;
    invalid constant text:='O16_BASELINE_WRITE_INVALID';
BEGIN
    IF (p_batch.state,p_batch.row_version) IS DISTINCT FROM ('SEALED',1)
       OR p_batch.expected_line_count<=0 OR cardinality(p_lines) IS DISTINCT FROM p_batch.expected_line_count
       OR p_batch.sealed_at IS DISTINCT FROM p_batch.created_at THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    draft.state:='DRAFT'; draft.row_version:=0; draft.sealed_at:=NULL;
    INSERT INTO dayu_platform.baseline_allocation_batches SELECT (draft).* RETURNING * INTO STRICT stored;
    IF stored IS DISTINCT FROM draft THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    FOREACH planned IN ARRAY p_lines LOOP
        INSERT INTO dayu_platform.baseline_allocation_lines SELECT (planned).* RETURNING * INTO STRICT line;
        IF line IS DISTINCT FROM planned THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    END LOOP;
    UPDATE dayu_platform.baseline_allocation_batches b SET state='SEALED',row_version=1,sealed_at=p_batch.sealed_at
    WHERE (b.tenant_id,b.baseline_allocation_batch_id,b.baseline_version,b.baseline_sha256,b.state,b.row_version)
        =(draft.tenant_id,draft.baseline_allocation_batch_id,draft.baseline_version,draft.baseline_sha256,'DRAFT',0)
    RETURNING b.* INTO STRICT stored;
    IF stored IS DISTINCT FROM p_batch THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
END;
$body$;
ALTER FUNCTION dayu_platform._write_staged_o16_baseline_rows_v1(dayu_platform.baseline_allocation_batches,dayu_platform.baseline_allocation_lines[])
OWNER TO dayu_o16_capture_writer;
REVOKE ALL ON FUNCTION dayu_platform._write_staged_o16_baseline_rows_v1(dayu_platform.baseline_allocation_batches,dayu_platform.baseline_allocation_lines[])
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform._write_staged_o16_baseline_rows_v1(dayu_platform.baseline_allocation_batches,dayu_platform.baseline_allocation_lines[])
TO dayu_platform_function_owner;

-- 使用相同的 Q02 收据和 Q22/Q23 V2 指纹封存完整原生行集。
CREATE FUNCTION dayu_platform._publish_staged_o16_baseline_v1(
    p_scope_identity json,p_native_policy dayu_platform.quant_policy_snapshots,
    p_artifact_id uuid,p_document json,p_canonical_bytes bytea,p_input_fingerprint character,
    p_lines dayu_platform.baseline_allocation_lines[],p_execution_tail json[]
) RETURNS dayu_platform.baseline_allocation_batches LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    p_tenant uuid:=(p_scope_identity->>'tenant_id')::uuid;
    digests record;
    expected dayu_platform.baseline_allocation_batches%ROWTYPE;
    existing dayu_platform.baseline_allocation_batches%ROWTYPE;
    line dayu_platform.baseline_allocation_lines%ROWTYPE;
    lines dayu_platform.baseline_allocation_lines[]:=ARRAY[]::dayu_platform.baseline_allocation_lines[];
    actual_lines dayu_platform.baseline_allocation_lines[];
    line_index integer;
    artifact dayu_platform.quant_artifacts%ROWTYPE;
    actual_artifact dayu_platform.quant_artifacts%ROWTYPE;
    execution_bytes bytea;
    identity json;
    receipt json;
    profile json:=p_document->'header'->'profile';
    sources json[];
    stamp text;
    present boolean;
    artifact_present boolean;
    invalid constant text:='O16_BASELINE_RETAINED_STATE_INVALID';
BEGIN
    PERFORM dayu_o08_policy_source._assert_native_q02_guard_v1();
    expected:=json_populate_record(NULL::dayu_platform.baseline_allocation_batches,p_scope_identity);
    SELECT b.* INTO existing FROM dayu_platform.baseline_allocation_batches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,b.decision_batch_id,
           b.decision_batch_version,b.decision_batch_sha256,b.arm_id,b.arm_code,b.portfolio_id,b.portfolio_version,b.portfolio_sha256)
        =(expected.tenant_id,expected.experiment_id,expected.experiment_version,expected.experiment_config_sha256,expected.decision_batch_id,
          expected.decision_batch_version,expected.decision_batch_sha256,expected.arm_id,expected.arm_code,expected.portfolio_id,
          expected.portfolio_version,expected.portfolio_sha256);
    present:=FOUND;
    expected.created_at:=CASE WHEN present THEN existing.created_at ELSE transaction_timestamp() END;
    IF expected.created_at IS NULL OR expected.created_at>transaction_timestamp()
       OR expected.created_at<(p_document->>'first_capture_at')::timestamptz THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    stamp:=to_char(expected.created_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"');
    sources:=ARRAY(SELECT value FROM json_array_elements(p_document->'sources'->'sources') WITH ORDINALITY s ORDER BY s.ordinality);
    artifact.tenant_id:=p_tenant; artifact.artifact_id:=p_artifact_id; artifact.artifact_version:=1;
    artifact.schema_name:='investment.baseline-input-snapshot'; artifact.schema_version:=1;
    artifact.state:='SEALED'; artifact.row_version:=2; artifact.media_type:='application/json'; artifact.content_mode:='INLINE';
    artifact.created_at:=expected.created_at; artifact.sealed_at:=expected.created_at;
    artifact.inline_bytes:=p_canonical_bytes;
    artifact.artifact_content_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_PG_RETAINED_BUSINESS_CONTENT_V1',
        dayu_platform.encode_pg_retained_json_value_v1(json_build_object('schema_name',artifact.schema_name,'schema_version',1,
            'profile_name',profile->'profile_name','profile_version',1),1)||decode('00','hex')||
        dayu_platform.encode_pg_retained_json_value_v1(json_build_object('logical_document',p_document,
            'storage',json_build_object('kind','INLINE'),'source_refs',to_json(sources)),1));
    artifact.producer_receipt_schema_name:='investment.artifact-producer-receipt'; artifact.producer_receipt_schema_version:=1;
    execution_bytes:=dayu_platform.encode_pg_retained_json_value_v1(to_json(
        ARRAY[p_scope_identity]||p_execution_tail||ARRAY[to_json(p_input_fingerprint)]),1);
    receipt:=json_build_object('receipt_schema',json_build_object('name',artifact.producer_receipt_schema_name,'version',1),
        'tenant_id',p_tenant,'artifact',json_build_object('artifact_id',artifact.artifact_id,'artifact_version',1,
            'artifact_content_sha256',artifact.artifact_content_sha256,'schema_name',artifact.schema_name,'schema_version',1,
            'media_type','application/json','content_mode','INLINE'),
        'producer',profile::jsonb||jsonb_build_object('producer_id',dayu_platform._economic_uuid_v1_internal(
            convert_to('O16_BASELINE_PRODUCER_V1:'||p_tenant::text,'UTF8'))),'issued_at',stamp,'source_refs',to_json(sources),
        'authentication',json_build_object('kind','INTERNAL_PRODUCER','authority_route','investment.staged-o16-baseline',
            'authority_binding_sha256',dayu_platform._economic_hash_v1_internal('DAYU_STAGED_O16_BASELINE_ISSUANCE_V1',execution_bytes),
            'execution_schema_name','investment.staged-o16-baseline-execution','execution_schema_version',1,
            'execution_bytes_base64',replace(encode(execution_bytes,'base64'),chr(10),'')));
    artifact.producer_receipt_bytes:=dayu_platform.encode_pg_retained_json_value_v1(receipt,1);
    artifact.producer_receipt_sha256:=encode(sha256(artifact.producer_receipt_bytes),'hex');
    identity:=json_build_object('tenant_id',p_tenant,'artifact_id',artifact.artifact_id,'artifact_version',1,
        'artifact_content_sha256',artifact.artifact_content_sha256,'schema_name',artifact.schema_name,'schema_version',1,
        'state','SEALED','producer_receipt_schema_name',artifact.producer_receipt_schema_name,'producer_receipt_schema_version',1,
        'producer_receipt_sha256',artifact.producer_receipt_sha256);
    PERFORM dayu_platform.check_pg_retained_original_receipt_v1(json_build_object('source',identity,
        'producer_receipt_bytes_hex',encode(artifact.producer_receipt_bytes,'hex'),'content_mode','INLINE','media_type','application/json'));
    IF dayu_platform.hash_pg_retained_candidate_business_content_v1(identity,p_document,'INLINE',NULL,sources)
        IS DISTINCT FROM artifact.artifact_content_sha256::text THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    expected.policy_snapshot_id:=p_native_policy.policy_snapshot_id;
    expected.policy_snapshot_version:=p_native_policy.policy_snapshot_version;
    expected.policy_snapshot_sha256:=p_native_policy.policy_snapshot_sha256;
    expected.expected_line_count:=cardinality(p_lines); expected.input_fingerprint:=p_input_fingerprint;
    expected.baseline_input_artifact_id:=artifact.artifact_id; expected.baseline_input_artifact_version:=1;
    expected.baseline_input_artifact_content_sha256:=artifact.artifact_content_sha256;
    expected.baseline_input_schema_name:=artifact.schema_name; expected.baseline_input_schema_version:=1;
    expected.baseline_input_artifact_state:='SEALED'; expected.state:='SEALED'; expected.row_version:=1;
    expected.sealed_at:=expected.created_at;
    FOREACH line IN ARRAY p_lines LOOP
        line.created_at:=expected.created_at;
        lines:=array_append(lines,line);
    END LOOP;
    SELECT * INTO STRICT digests FROM dayu_platform._derive_o16_baseline_digests_v2(expected,lines);
    expected.baseline_sha256:=digests.baseline_sha256;
    FOR line_index IN 1..cardinality(lines) LOOP
        line:=lines[line_index];
        line.baseline_sha256:=expected.baseline_sha256;
        line.line_sha256:=digests.line_sha256s[line_index];
        lines[line_index]:=line;
    END LOOP;
    SELECT a.* INTO actual_artifact FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version)=(p_tenant,artifact.artifact_id,1);
    artifact_present:=FOUND;
    IF present THEN
        SELECT array_agg(l ORDER BY l.line_ordinal) INTO actual_lines FROM dayu_platform.baseline_allocation_lines l
        WHERE (l.tenant_id,l.baseline_allocation_batch_id,l.baseline_version)
            =(p_tenant,expected.baseline_allocation_batch_id,1);
        IF existing IS DISTINCT FROM expected OR actual_lines IS DISTINCT FROM lines
           OR actual_artifact IS DISTINCT FROM artifact THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        RETURN existing;
    END IF;
    IF artifact_present THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    PERFORM dayu_platform._write_staged_o16_capture_q02_v1(artifact);
    PERFORM dayu_platform._write_staged_o16_baseline_rows_v1(expected,lines);
    RETURN expected;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_platform._publish_staged_o16_baseline_v1(
    json,dayu_platform.quant_policy_snapshots,uuid,json,bytea,character,dayu_platform.baseline_allocation_lines[],json[])
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._publish_staged_o16_baseline_v1(
    json,dayu_platform.quant_policy_snapshots,uuid,json,bytea,character,dayu_platform.baseline_allocation_lines[],json[])
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_platform._materialize_staged_o16_baseline_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_batch uuid,p_batch_version bigint,p_batch_sha character,
    p_unit uuid,p_unit_version bigint,p_unit_sha character,p_candidate uuid,p_security uuid,
    p_portfolio uuid,p_portfolio_version bigint,p_portfolio_sha character
) RETURNS dayu_platform.baseline_allocation_batches LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    input record;
    allocation record;
    line dayu_platform.baseline_allocation_lines%ROWTYPE;
    unit json;
    scope_identity json;
BEGIN
    SELECT * INTO STRICT input FROM dayu_platform._build_staged_o16_baseline_input_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha,
        p_unit,p_unit_version,p_unit_sha,p_candidate,p_security,p_portfolio,p_portfolio_version,p_portfolio_sha);
    unit:=input.document->'units'->0;
    SELECT * INTO STRICT allocation FROM dayu_platform._allocate_staged_o16_opening_v1(input.native_policy,
        (unit->>'current_settled_quantity')::numeric,(unit->'raw_settled_target_quantity'->>'value')::numeric,
        input.lot_size,input.reference_price_minor,input.available_cash_minor,
        coalesce((unit->'selected_sell_lot'->>'available_quantity')::numeric,0));
    scope_identity:=json_build_object('tenant_id',p_tenant,'experiment_id',p_experiment,
        'experiment_version',p_experiment_version,'experiment_config_sha256',p_experiment_sha,
        'decision_batch_id',p_batch,'decision_batch_version',p_batch_version,'decision_batch_sha256',p_batch_sha,
        'arm_id',(input.native_portfolio).arm_id,'arm_code',(input.native_portfolio).arm_code,
        'portfolio_id',p_portfolio,'portfolio_version',p_portfolio_version,'portfolio_sha256',p_portfolio_sha,
        'baseline_allocation_batch_id',input.document->'scope'->'baseline_allocation_batch_id','baseline_version',1);
    line:=jsonb_populate_record(NULL::dayu_platform.baseline_allocation_lines,
        to_jsonb(input.native_unit)||scope_identity::jsonb);
    line.line_ordinal:=0; line.current_quantity:=(unit->>'current_settled_quantity')::numeric;
    line.delta_quantity:=allocation.quantity; line.baseline_target_quantity:=line.current_quantity+line.delta_quantity;
    line.side:=CASE WHEN line.delta_quantity>0 THEN 'BUY' WHEN line.delta_quantity<0 THEN 'SELL' ELSE 'HOLD' END;
    line.risk_direction:=CASE WHEN line.delta_quantity>0 THEN 'INCREASING' WHEN line.delta_quantity<0 THEN 'REDUCING' ELSE 'NEUTRAL' END;
    line.lot_size:=input.lot_size; line.reference_price_minor:=input.reference_price_minor;
    line.required_cash_minor:=allocation.required_cash; line.no_trade_reason:=allocation.hold_reason;
    line.eligibility_disposition:=(input.native_unit).eligibility_result;
    RETURN dayu_platform._publish_staged_o16_baseline_v1(scope_identity,input.native_policy,
        input.input_artifact_id,input.document,input.canonical_bytes,input.input_fingerprint,ARRAY[line],
        ARRAY[to_json(p_unit),to_json(p_unit_version),to_json(p_unit_sha),to_json(p_candidate),to_json(p_security)]);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_BASELINE_RETAINED_STATE_INVALID';
END;
$body$;
ALTER FUNCTION dayu_platform._materialize_staged_o16_baseline_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,uuid,uuid,uuid,bigint,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._materialize_staged_o16_baseline_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,uuid,uuid,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;


-- 三个自己的组合共用原 C13 锁顺序。完整取得 Q15 锁后才进入捕获或写入。
CREATE FUNCTION dayu_platform._materialize_staged_o16_opening_batch_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_batch uuid,p_batch_version bigint,p_batch_sha character,
    p_unit uuid,p_unit_version bigint,p_unit_sha character,p_candidate uuid,p_security uuid
) RETURNS SETOF dayu_platform.baseline_allocation_batches
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    population record;
    slot dayu_platform.quant_decision_slots%ROWTYPE;
    portfolio dayu_platform.shadow_portfolios%ROWTYPE;
    portfolios dayu_platform.shadow_portfolios[]:=ARRAY[]::dayu_platform.shadow_portfolios[];
    invalid constant text:='O16_BASELINE_ARM_POPULATION_INVALID';
BEGIN
    SELECT * INTO STRICT population FROM dayu_platform._read_o26_eligible_population_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,
        p_batch,p_batch_version,p_batch_sha,p_unit,p_unit_version,p_unit_sha,p_candidate,p_security);
    IF (population.batch).expected_unit_count IS DISTINCT FROM 1 OR cardinality(population.slots) IS DISTINCT FROM 3 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- O26 已核实并按 Q0、A1、A2 顺序返回三个同单元原生槽。
    FOREACH slot IN ARRAY population.slots LOOP
        SELECT p.* INTO STRICT portfolio FROM dayu_platform.shadow_portfolios p
        WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,p.arm_id,p.arm_code)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,slot.arm_id,slot.arm_code)
        ORDER BY p.portfolio_id,p.portfolio_version FOR UPDATE;
        IF (portfolio.state,portfolio.head_economic_commit_ordinal) IS DISTINCT FROM ('OPEN',1) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        portfolios:=array_append(portfolios,portfolio);
    END LOOP;
    FOREACH portfolio IN ARRAY portfolios LOOP
        PERFORM dayu_platform._seal_staged_o16_economic_capture_v1(
            p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha,
            p_unit,p_unit_version,p_unit_sha,p_candidate,p_security,
            portfolio.portfolio_id,portfolio.portfolio_version,portfolio.portfolio_sha256);
        RETURN NEXT dayu_platform._materialize_staged_o16_baseline_v1(
            p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha,
            p_unit,p_unit_version,p_unit_sha,p_candidate,p_security,
            portfolio.portfolio_id,portfolio.portfolio_version,portfolio.portfolio_sha256);
    END LOOP;
    RETURN;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_platform._materialize_staged_o16_opening_batch_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,uuid,uuid)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._materialize_staged_o16_opening_batch_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,uuid,uuid)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;


-- 首开仓整批计划取经审核的 Q03–Q08 与同臂锁定账本，不把输出写回账本。
CREATE FUNCTION dayu_platform._plan_staged_o16_cohort_opening_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_batch uuid,p_batch_version bigint,p_batch_sha character,p_arm text,
    p_portfolio uuid,p_portfolio_version bigint,p_portfolio_sha character
) RETURNS TABLE (derived_nav_minor numeric,available_cash_minor numeric,remaining_cash_minor numeric,
    settlement_cash_account_id uuid,opening_commit_sha256 character,units json,
    input_snapshot_sources json,market_sources json,knowledge json)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' SET DateStyle='ISO,YMD' AS $body$
DECLARE
    evidence record;
    opening record;
    arm_id uuid;
    member jsonb;
    pending jsonb:='[]'::jsonb;
    planned jsonb;
    security uuid;
    disposition text;
    reference_price numeric;
    weight_ppm integer;
    current_quantity numeric;
    requested_target numeric;
    lot_size numeric;
    sell_lot json;
    allocation record;
    delta numeric;
    cost numeric;
    reason text;
    invalid constant text:='O16_COHORT_OPENING_PLAN_INVALID';
BEGIN
    SELECT * INTO STRICT evidence FROM dayu_platform._read_o16_cohort_market_evidence_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha,p_arm);
    SELECT a.arm_id INTO STRICT arm_id FROM dayu_platform.quant_experiment_arms a
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,a.arm_code)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_arm);
    SELECT * INTO STRICT opening FROM dayu_platform._read_o16_verified_opening_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,arm_id,p_arm::varchar,
        p_portfolio,p_portfolio_version,p_portfolio_sha,evidence.native_policy);
    PERFORM dayu_platform._o16_g02_economic_manifest_v1(opening.genesis_commit,opening.funding_artifact,opening.funding_bytes);
    PERFORM dayu_platform._o16_g02_economic_manifest_v1(opening.opening_commit,opening.opening_artifact,opening.opening_bytes);
    PERFORM dayu_platform._o16_opening_empty_rowsets_v1(p_tenant,p_portfolio,p_portfolio_version);
    IF EXISTS (SELECT 1 FROM unnest(opening.position_lots) l
        WHERE NOT EXISTS (SELECT 1 FROM json_array_elements(evidence.units) u
            WHERE (u.value->'mark'->>'security_id')::uuid=l.security_id
              AND (u.value->>'mark_price_minor')::numeric IS NOT NULL)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT (opening.cash).balance_minor+coalesce(sum(l.quantity*(u.value->>'mark_price_minor')::numeric),0)
    INTO derived_nav_minor FROM unnest(opening.position_lots) l
    JOIN json_array_elements(evidence.units) u ON (u.value->'mark'->>'security_id')::uuid=l.security_id;
    PERFORM dayu_platform.fee_m_json_v1(derived_nav_minor);
    settlement_cash_account_id:=opening.settlement_cash_account_id;
    opening_commit_sha256:=opening.opening_commit_sha256;
    available_cash_minor:=(opening.cash).balance_minor-(opening.cash).reserved_minor;
    remaining_cash_minor:=available_cash_minor;

    FOR member IN SELECT value FROM jsonb_array_elements(evidence.units::jsonb) LOOP
        security:=(member->'mark'->>'security_id')::uuid;
        disposition:=CASE WHEN member->>'slot_id' IS NULL THEN 'INELIGIBLE' ELSE 'ELIGIBLE' END;
        lot_size:=(member->>'lot_size')::numeric;
        reference_price:=(member->>'reference_price_minor')::numeric;
        weight_ppm:=(member->'declared_weight'->>'target_weight_ppm')::integer;
        SELECT coalesce(sum(l.settled_quantity),0) INTO current_quantity
        FROM unnest(opening.position_lots) l WHERE l.security_id=security;
        PERFORM dayu_platform.fee_m_json_v1(current_quantity);
        requested_target:=NULL;
        sell_lot:=json_build_object('kind','ABSENT');
        IF disposition='ELIGIBLE' THEN
            IF reference_price IS NULL OR (weight_ppm<>0 AND reference_price=0) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_BASELINE_REFERENCE_UNAVAILABLE';
            END IF;
            requested_target:=CASE WHEN weight_ppm=0 THEN 0
                ELSE div(derived_nav_minor*weight_ppm,1000000*reference_price) END;
            PERFORM dayu_platform.fee_m_json_v1(requested_target);
            IF requested_target<current_quantity THEN
                sell_lot:=dayu_platform._select_staged_o16_opening_sell_lot_v1(opening.opening_commit,
                    opening.position_lots,opening.transactions,opening.postings,security,lot_size);
            END IF;
        END IF;
        pending:=pending||jsonb_build_array(member||jsonb_build_object('eligibility_disposition',disposition,
            'current_quantity',current_quantity,'raw_settled_target_quantity',requested_target,'selected_sell_lot',sell_lot));
    END LOOP;

    -- 顺序独立于输出顺序：卖出费用先扣，同方向保留 C13 原序，卖出收入不计入可用现金。
    planned:=pending;
    FOR member IN
        SELECT value FROM jsonb_array_elements(pending)
        ORDER BY ((value->>'raw_settled_target_quantity')::numeric < (value->>'current_quantity')::numeric) DESC NULLS LAST,
                 (value->>'ordinal')::int
    LOOP
        current_quantity:=(member->>'current_quantity')::numeric;
        requested_target:=(member->>'raw_settled_target_quantity')::numeric;
        IF member->>'eligibility_disposition'='INELIGIBLE' THEN
            delta:=0;
            cost:=0;
            reason:='UNIT_INELIGIBLE';
        ELSE
            SELECT * INTO STRICT allocation FROM dayu_platform._allocate_staged_o16_opening_v1(
                evidence.native_policy,current_quantity,requested_target,(member->>'lot_size')::numeric,
                (member->>'reference_price_minor')::numeric,remaining_cash_minor,
                coalesce((member->'selected_sell_lot'->>'available_quantity')::numeric,0));
            delta:=allocation.quantity;
            cost:=allocation.required_cash;
            reason:=allocation.hold_reason;
        END IF;
        remaining_cash_minor:=remaining_cash_minor-cost;
        planned:=jsonb_set(planned,ARRAY[member->>'ordinal'],member||jsonb_build_object(
            'baseline_target_quantity',current_quantity+delta,'delta_quantity',delta,'required_cash_minor',cost,
            'side',CASE WHEN delta>0 THEN 'BUY' WHEN delta<0 THEN 'SELL' ELSE 'HOLD' END,
            'risk_direction',CASE WHEN delta>0 THEN 'INCREASING' WHEN delta<0 THEN 'REDUCING' ELSE 'NEUTRAL' END,
            'no_trade_reason',reason),false);
    END LOOP;
    units:=planned::json;
    input_snapshot_sources:=evidence.input_snapshot_sources;
    market_sources:=evidence.market_sources;
    knowledge:=evidence.knowledge;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_platform._plan_staged_o16_cohort_opening_v1(uuid,uuid,bigint,character,uuid,bigint,character,text,uuid,bigint,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._plan_staged_o16_cohort_opening_v1(uuid,uuid,bigint,character,uuid,bigint,character,text,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- 以完整 C13 为计算输入。每个组合封存一个经济捕获、一个输入和完整有序的分配。
CREATE FUNCTION dayu_platform._materialize_staged_o16_cohort_arm_v1(
    p_batch dayu_platform.quant_decision_batches,p_portfolio dayu_platform.shadow_portfolios
) RETURNS dayu_platform.baseline_allocation_batches
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' SET DateStyle='ISO,YMD' AS $body$
DECLARE
    cohort record;
    plan record;
    physical record;
    encoded record;
    ids record;
    source_refs json[];
    programme_path json[]:=ARRAY[json_build_object('kind','FIELD','name','programme'),
                                json_build_object('kind','FIELD','name','evidence_sources')];
    programme json;
    capture dayu_platform.quant_artifacts%ROWTYPE;
    retained json;
    capture_identity json;
    scope_identity json;
    baseline_scope json;
    policy_document json;
    account json;
    units json[]:=ARRAY[]::json[];
    lines dayu_platform.baseline_allocation_lines[]:=ARRAY[]::dayu_platform.baseline_allocation_lines[];
    member dayu_platform.quant_experiment_units%ROWTYPE;
    planned json;
    target json;
    line dayu_platform.baseline_allocation_lines%ROWTYPE;
    invalid constant text:='O16_BASELINE_COHORT_INVALID';
BEGIN
    SELECT * INTO STRICT cohort FROM dayu_platform._read_o16_baseline_cohort_v1(
        p_batch.tenant_id,p_batch.experiment_id,p_batch.experiment_version,p_batch.experiment_config_sha256,
        p_batch.decision_batch_id,p_batch.decision_batch_version,p_batch.decision_batch_sha256);
    SELECT * INTO STRICT plan FROM dayu_platform._plan_staged_o16_cohort_opening_v1(
        p_batch.tenant_id,p_batch.experiment_id,p_batch.experiment_version,p_batch.experiment_config_sha256,
        p_batch.decision_batch_id,p_batch.decision_batch_version,p_batch.decision_batch_sha256,p_portfolio.arm_code,
        p_portfolio.portfolio_id,p_portfolio.portfolio_version,p_portfolio.portfolio_sha256);
    SELECT * INTO STRICT physical FROM dayu_platform._capture_o16_portfolio_opening_physical_v1(
        p_batch.tenant_id,p_batch.experiment_id,p_batch.experiment_version,p_batch.experiment_config_sha256,
        p_portfolio.arm_id,p_portfolio.arm_code,p_portfolio.portfolio_id,p_portfolio.portfolio_version,
        p_portfolio.portfolio_sha256,cohort.policy);
    IF physical.settlement_cash_account_id IS DISTINCT FROM plan.settlement_cash_account_id
       OR plan.opening_commit_sha256 IS DISTINCT FROM p_portfolio.head_economic_commit_sha256 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    scope_identity:=json_build_object('tenant_id',p_batch.tenant_id,'experiment_id',p_batch.experiment_id,
        'experiment_version',p_batch.experiment_version,'experiment_config_sha256',p_batch.experiment_config_sha256,
        'decision_batch_id',p_batch.decision_batch_id,'decision_batch_version',p_batch.decision_batch_version,
        'decision_batch_sha256',p_batch.decision_batch_sha256,'arm_id',p_portfolio.arm_id,'arm_code',p_portfolio.arm_code,
        'portfolio_id',p_portfolio.portfolio_id,'portfolio_version',p_portfolio.portfolio_version,
        'portfolio_sha256',p_portfolio.portfolio_sha256,'baseline_version',1);
    SELECT * INTO STRICT ids FROM dayu_platform._derive_o16_baseline_ids_v2(
        json_populate_record(NULL::dayu_platform.baseline_allocation_batches,scope_identity));
    scope_identity:=(scope_identity::jsonb||jsonb_build_object('baseline_allocation_batch_id',ids.baseline_id))::json;
    SELECT * INTO STRICT capture FROM dayu_platform._seal_staged_o16_capture_document_v1(
        p_batch.tenant_id,physical.capture_document,dayu_platform.encode_pg_retained_json_value_v1(
            json_build_array('C13',scope_identity),1),true);
    retained:=dayu_platform.parse_pg_retained_canonical_document_v1(capture.inline_bytes);
    capture_identity:=json_build_object('tenant_id',capture.tenant_id,'artifact_id',capture.artifact_id,
        'artifact_version',capture.artifact_version,'artifact_content_sha256',capture.artifact_content_sha256,
        'schema_name',capture.schema_name,'schema_version',capture.schema_version,'state',capture.state,
        'producer_receipt_schema_name',capture.producer_receipt_schema_name,
        'producer_receipt_schema_version',capture.producer_receipt_schema_version,
        'producer_receipt_sha256',capture.producer_receipt_sha256);
    PERFORM dayu_platform._rr_t_sealedartifactidentityv1_f2d51428(capture_identity);
    baseline_scope:=json_build_object('tenant_id',p_batch.tenant_id,'experiment',retained->'scope'->'experiment',
        'decision_batch',dayu_platform._encode_o16_opening_physical_row_v1(13,to_json(cohort.batch)),
        'arm',retained->'scope'->'arm','portfolio',retained->'economic_head',
        'baseline_allocation_batch_id',ids.baseline_id,'baseline_version',1);
    PERFORM dayu_platform._rr_t_baselinescopev1_7f26c0f2(baseline_scope);
    policy_document:=dayu_platform.parse_pg_retained_canonical_document_v1((cohort.policy).policy_bytes);
    account:=json_build_object('opening',retained->'opening',
        'funding_cash_ordinal',(policy_document->>'settlement_funding_cash_ordinal')::bigint,
        'cash_account',retained->'cash_accounts'->'rows'->0);
    PERFORM dayu_platform._rr_t_accountselectionv1_2de9c9b7(account);
    programme:=cohort.weight_document->'programme';
    PERFORM dayu_platform.check_pg_retained_whole_source_set_v1(programme->'evidence_sources',p_batch.tenant_id,
        cohort.weight_document->'header'->'schema',programme_path);
    source_refs:=ARRAY(SELECT value FROM json_array_elements(programme->'evidence_sources'->'sources') WITH ORDINALITY s
                       ORDER BY s.ordinality);
    programme:=jsonb_set(programme::jsonb,ARRAY['evidence_sources'],
        dayu_platform._staged_o16_baseline_source_set_v1(p_batch.tenant_id,programme_path,source_refs)::jsonb,false)::json;
    PERFORM dayu_platform._rr_t_strategyprogrammev1_5910048c(programme);
    FOREACH member IN ARRAY cohort.members LOOP
        planned:=plan.units->member.unit_ordinal;
        IF planned IS NULL OR planned->>'eligibility_disposition' IS DISTINCT FROM member.eligibility_result
           OR (planned->'unit')::jsonb IS DISTINCT FROM
               dayu_platform._encode_o16_opening_physical_row_v1(12,to_json(member))::jsonb THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        target:=CASE WHEN planned->>'raw_settled_target_quantity' IS NULL THEN json_build_object('kind','NONE')
            ELSE json_build_object('kind','VALUE','value',planned->'raw_settled_target_quantity') END;
        units:=array_append(units,json_build_object(
            'ordinal',member.unit_ordinal,'unit',planned->'unit','declared_weight',planned->'declared_weight',
            'mark',json_build_object('kind','VALUE','value',planned->'mark'),'reference',planned->'reference',
            'historical_instrument',json_build_object('kind','VALUE','value',planned->'historical_instrument'),
            'execution_instrument',json_build_object('kind','VALUE','value',planned->'execution_instrument'),
            'current_settled_quantity',planned->'current_quantity','unsettled_quantity',0,
            'pending_buy_quantity',0,'pending_sell_quantity',0,
            'economic_target_quantity',target,'raw_settled_target_quantity',target,'settlement_account',account,
            'selected_sell_lot',planned->'selected_sell_lot','source_evidence',planned->'source_evidence'));
        line:=jsonb_populate_record(NULL::dayu_platform.baseline_allocation_lines,
            to_jsonb(member)||scope_identity::jsonb||planned::jsonb);
        line.line_ordinal:=member.unit_ordinal;
        lines:=array_append(lines,line);
    END LOOP;
    PERFORM dayu_platform._rr_t_knowledgewindowv1_a9ed219d(plan.knowledge);
    PERFORM dayu_platform._rr_t_currencyunitv1_6fd1494e(policy_document->'currency_unit');
    SELECT * INTO STRICT encoded FROM dayu_platform._encode_staged_o16_baseline_input_v1(
        p_batch.tenant_id,json_build_object('baseline_scope',baseline_scope,'programme',programme,'knowledge',plan.knowledge,
            'input_snapshot_sources',plan.input_snapshot_sources,'policy',cohort.policy_artifact,'strategy_weights',cohort.weight_artifact,
            'own_economic_capture',capture_identity,'market_sources',plan.market_sources,'funding',retained->'funding',
            'opening',retained->'opening','derived_nav_minor',plan.derived_nav_minor,'currency_unit',policy_document->'currency_unit',
            'first_capture_at',capture.created_at,'retained_capture',retained),to_json(units),NULL);
    RETURN dayu_platform._publish_staged_o16_baseline_v1(scope_identity,cohort.policy,ids.input_artifact_id,
        encoded.document,encoded.canonical_bytes,encoded.input_fingerprint,lines,ARRAY[to_json('C13'::text)]);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_platform._materialize_staged_o16_cohort_arm_v1(dayu_platform.quant_decision_batches,dayu_platform.shadow_portfolios)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._materialize_staged_o16_cohort_arm_v1(dayu_platform.quant_decision_batches,dayu_platform.shadow_portfolios)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_platform._materialize_staged_o16_cohort_baselines_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_batch uuid,p_batch_version bigint,p_batch_sha character
) RETURNS SETOF dayu_platform.baseline_allocation_batches
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    cohort record;
    single_unit dayu_platform.quant_experiment_units%ROWTYPE;
    arm record;
    portfolio dayu_platform.shadow_portfolios%ROWTYPE;
    portfolios dayu_platform.shadow_portfolios[]:=ARRAY[]::dayu_platform.shadow_portfolios[];
    invalid constant text:='O16_BASELINE_ARM_POPULATION_INVALID';
BEGIN
    SELECT * INTO STRICT cohort FROM dayu_platform._read_o16_baseline_cohort_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha);
    IF cardinality(cohort.members)=1 THEN
        single_unit:=(cohort.members)[1];
        IF single_unit.eligibility_result='ELIGIBLE' THEN
            RETURN QUERY SELECT * FROM dayu_platform._materialize_staged_o16_opening_batch_v1(
                p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha,
                single_unit.unit_id,single_unit.unit_version,single_unit.unit_sha256,single_unit.candidate_id,single_unit.security_id);
            RETURN;
        END IF;
    END IF;
    FOR arm IN
        SELECT a.arm_id,a.arm_code FROM dayu_platform.quant_experiment_arms a
        WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha) AND a.arm_code IN ('Q0','A1','A2')
        ORDER BY array_position(ARRAY['Q0','A1','A2'],a.arm_code::text)
    LOOP
        SELECT p.* INTO STRICT portfolio FROM dayu_platform.shadow_portfolios p
        WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,p.arm_id,p.arm_code)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,arm.arm_id,arm.arm_code)
        ORDER BY p.portfolio_id,p.portfolio_version FOR UPDATE;
        IF (portfolio.state,portfolio.head_economic_commit_ordinal) IS DISTINCT FROM ('OPEN',1) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        portfolios:=array_append(portfolios,portfolio);
    END LOOP;
    IF cardinality(portfolios)<>3 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOREACH portfolio IN ARRAY portfolios LOOP
        RETURN NEXT dayu_platform._materialize_staged_o16_cohort_arm_v1(cohort.batch,portfolio);
    END LOOP;
    RETURN;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_platform._materialize_staged_o16_cohort_baselines_v1(uuid,uuid,bigint,character,uuid,bigint,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._materialize_staged_o16_cohort_baselines_v1(uuid,uuid,bigint,character,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
