-- 仅补齐已获租户 RLS 保护的原物理来源列。
GRANT SELECT (manifest_bytes,row_version,input_schema_name,input_schema_version)
ON dayu_platform.quant_input_snapshots TO dayu_platform_function_owner;
GRANT SELECT (manifest_bytes,row_version,event_policy_sha256)
ON dayu_platform.quant_market_event_snapshots TO dayu_platform_function_owner;
GRANT SELECT (manifest_bytes,sealed_at,created_at,row_version,expected_item_count)
ON dayu_platform.quant_evidence_bundles TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256,item_ordinal,
    artifact_id,artifact_version,artifact_content_sha256,extraction_identity_bytes,extraction_identity_sha256,
    evidence_at,item_sha256,created_at)
ON dayu_platform.quant_evidence_bundle_items TO dayu_platform_function_owner;

CREATE FUNCTION dayu_platform._read_staged_o16_unit_sources_v1(
    p_unit dayu_platform.quant_experiment_units,p_ref json,p_data_sha character,
    p_mark json,p_mark_sha character,p_knowledge json
) RETURNS TABLE (input_snapshot_sources json,unit_source_evidence json,unit_population json)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    snapshot record;
    item record;
    bundle record;
    a record;
    market_identity json;
    market_doc json;
    market_receipt json;
    market_roster json[];
    data_key json;
    event_key json;
    quote_asset json;
    extraction bytea;
    artifact_key json;
    expected json;
    sources json[];
    invalid constant text:='O16_UNIT_SOURCE_POPULATION_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner'
       OR p_unit.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR current_setting('transaction_isolation')<>'repeatable read' OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    SELECT i.input_snapshot_id,i.input_snapshot_version,i.input_snapshot_sha256,i.manifest_bytes,
           m.market_event_snapshot_id,m.market_event_snapshot_version,m.market_event_snapshot_sha256,
           m.manifest_bytes AS market_manifest,m.event_policy_sha256,m.sealed_at AS market_sealed_at,
           m.artifact_id,m.artifact_version,m.artifact_content_sha256,
           d.data_snapshot_id,d.data_snapshot_version,d.data_snapshot_sha256,
           d.artifact_id AS data_artifact_id,d.artifact_version AS data_artifact_version,
           d.artifact_content_sha256 AS data_artifact_sha,v.valuation_snapshot_sha256
    INTO STRICT snapshot FROM dayu_platform.quant_input_snapshots i
    JOIN dayu_platform.quant_market_event_snapshots m USING (
        tenant_id,market_event_snapshot_id,market_event_snapshot_version,market_event_snapshot_sha256)
    JOIN dayu_platform.quant_data_snapshots d USING (tenant_id,data_snapshot_id,data_snapshot_version,data_snapshot_sha256)
    JOIN dayu_platform.quant_valuation_snapshots v USING (tenant_id,input_snapshot_id,input_snapshot_version,
        input_snapshot_sha256,market_event_snapshot_id,market_event_snapshot_version,market_event_snapshot_sha256)
    WHERE (i.tenant_id,i.input_snapshot_id,i.input_snapshot_version,i.input_snapshot_sha256,
           m.market_event_snapshot_id,m.market_event_snapshot_version,m.market_event_snapshot_sha256,
           v.valuation_snapshot_id,v.valuation_snapshot_version,v.valuation_snapshot_sha256)
        =(p_unit.tenant_id,p_unit.input_snapshot_id,p_unit.input_snapshot_version,p_unit.input_snapshot_sha256,
          p_unit.market_event_snapshot_id,p_unit.market_event_snapshot_version,p_unit.market_event_snapshot_sha256,
          p_unit.valuation_snapshot_id,p_unit.valuation_snapshot_version,p_unit.valuation_snapshot_sha256)
      AND (i.state,m.state,d.state,v.state)=('SEALED','SEALED','SEALED','SEALED')
      AND (i.row_version,m.row_version,v.row_version)=(1,1,1)
      AND (i.input_schema_name,i.input_schema_version)=('investment.staged-o16-input-parent-selection',1)
      AND greatest(d.sealed_at,m.sealed_at)<=i.sealed_at AND i.sealed_at<=v.sealed_at AND v.sealed_at<=p_unit.created_at
      AND (d.as_of_at,d.cutoff_at,d.calendar_snapshot_sha256)=(m.as_of_at,m.cutoff_at,m.calendar_snapshot_sha256);
    quote_asset:=json_build_array(snapshot.data_artifact_id,snapshot.data_artifact_version,snapshot.data_artifact_sha);
    IF snapshot.data_snapshot_sha256 IS DISTINCT FROM p_data_sha OR snapshot.valuation_snapshot_sha256 IS DISTINCT FROM p_mark_sha
       OR quote_asset::jsonb IS DISTINCT FROM jsonb_build_array(p_ref->'artifact_id',p_ref->'artifact_version',p_ref->'artifact_content_sha256') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    data_key:=json_build_array(snapshot.data_snapshot_id,snapshot.data_snapshot_version,snapshot.data_snapshot_sha256);
    event_key:=json_build_array(snapshot.market_event_snapshot_id,snapshot.market_event_snapshot_version,snapshot.market_event_snapshot_sha256);
    artifact_key:=json_build_array(snapshot.artifact_id,snapshot.artifact_version,snapshot.artifact_content_sha256);
    expected:=json_build_object('schema_name','investment.staged-o16-market-event-selection','schema_version',1,
        'tenant_id',p_unit.tenant_id,'snapshot_id',snapshot.market_event_snapshot_id,'artifact',artifact_key,
        'event_policy_sha256',snapshot.event_policy_sha256);
    IF snapshot.market_manifest IS DISTINCT FROM dayu_platform.encode_pg_retained_json_value_v1(expected,1)
       OR snapshot.market_event_snapshot_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
           'DAYU_STAGED_O16_UNIT_SNAPSHOT_V1',snapshot.market_manifest) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    expected:=json_build_object('schema_name','investment.staged-o16-input-parent-selection','schema_version',1,
        'tenant_id',p_unit.tenant_id,'snapshot_id',snapshot.input_snapshot_id,'security_id',p_unit.security_id,
        'data_snapshot',data_key,'market_event_snapshot',event_key);
    IF snapshot.manifest_bytes IS DISTINCT FROM dayu_platform.encode_pg_retained_json_value_v1(expected,1)
       OR snapshot.input_snapshot_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
           'DAYU_STAGED_O16_UNIT_SNAPSHOT_V1',snapshot.manifest_bytes) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT q.inline_bytes,q.producer_receipt_bytes,q.producer_receipt_schema_name,q.producer_receipt_schema_version,
           q.producer_receipt_sha256 INTO STRICT a FROM dayu_platform.quant_artifacts q
    WHERE (q.tenant_id,q.artifact_id,q.artifact_version,q.artifact_content_sha256)
        =(p_unit.tenant_id,snapshot.artifact_id,snapshot.artifact_version,snapshot.artifact_content_sha256)
      AND (q.schema_name,q.schema_version,q.state,q.row_version,q.media_type,q.content_mode)
        =('investment.market-price-input',1,'SEALED',2,'application/json','INLINE')
      AND q.sealed_at<=snapshot.market_sealed_at AND octet_length(q.inline_bytes) BETWEEN 1 AND 262144;
    market_identity:=json_build_object('tenant_id',p_unit.tenant_id,'artifact_id',snapshot.artifact_id,
        'artifact_version',snapshot.artifact_version,'artifact_content_sha256',snapshot.artifact_content_sha256,
        'schema_name','investment.market-price-input','schema_version',1,'state','SEALED',
        'producer_receipt_schema_name',a.producer_receipt_schema_name,'producer_receipt_schema_version',a.producer_receipt_schema_version,
        'producer_receipt_sha256',a.producer_receipt_sha256);
    market_doc:=dayu_platform.parse_pg_retained_canonical_document_v1(a.inline_bytes);
    market_receipt:=dayu_platform.check_pg_retained_original_receipt_v1(json_build_object('source',market_identity,
        'media_type','application/json','content_mode','INLINE','producer_receipt_bytes_hex',encode(a.producer_receipt_bytes,'hex')));
    market_roster:=dayu_platform.sources_pg_retained_market_price_input_v1(market_doc,market_identity,market_receipt);
    IF (market_doc->'knowledge')::jsonb IS DISTINCT FROM p_knowledge::jsonb
       OR market_receipt->'source_refs' IS NULL OR (market_receipt->'source_refs')::jsonb IS DISTINCT FROM to_jsonb(market_roster)
       OR dayu_platform.hash_pg_retained_candidate_business_content_v1(market_identity,market_doc,'INLINE',NULL,market_roster)
            IS DISTINCT FROM snapshot.artifact_content_sha256::text THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT b.expected_item_count,b.manifest_bytes,b.sealed_at,b.created_at INTO STRICT bundle
    FROM dayu_platform.quant_evidence_bundles b
    WHERE (b.tenant_id,b.evidence_bundle_id,b.evidence_bundle_version,b.evidence_bundle_sha256)
        =(p_unit.tenant_id,p_unit.evidence_bundle_id,p_unit.evidence_bundle_version,p_unit.evidence_bundle_sha256)
      AND (b.state,b.row_version)=('SEALED',1) AND b.sealed_at<=p_unit.created_at;
    SELECT i.item_ordinal,i.artifact_id,i.artifact_version,i.artifact_content_sha256,i.extraction_identity_bytes,
           i.extraction_identity_sha256,i.item_sha256,i.evidence_at,i.created_at
    INTO STRICT item FROM dayu_platform.quant_evidence_bundle_items i
    WHERE (i.tenant_id,i.evidence_bundle_id,i.evidence_bundle_version,i.evidence_bundle_sha256)
        =(p_unit.tenant_id,p_unit.evidence_bundle_id,p_unit.evidence_bundle_version,p_unit.evidence_bundle_sha256);
    extraction:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema_name','investment.staged-o16-prior-close-evidence','schema_version',1,
        'security_id',p_unit.security_id,'market_artifact',quote_asset,'purpose','OFFICIAL_UNADJUSTED_CLOSE'),1);
    IF (bundle.expected_item_count,item.item_ordinal) IS DISTINCT FROM (1,0)
       OR jsonb_build_array(item.artifact_id,item.artifact_version,item.artifact_content_sha256) IS DISTINCT FROM quote_asset::jsonb
       OR (item.evidence_at<=item.created_at AND item.created_at BETWEEN bundle.created_at AND bundle.sealed_at) IS NOT TRUE
       OR item.extraction_identity_bytes IS DISTINCT FROM extraction
       OR item.extraction_identity_sha256::text IS DISTINCT FROM encode(sha256(extraction),'hex')
       OR item.item_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal('DAYU_STAGED_O16_UNIT_EVIDENCE_ITEM_V1',
            dayu_platform.encode_pg_retained_json_value_v1(json_build_array(p_unit.tenant_id,p_unit.evidence_bundle_id,
                p_unit.evidence_bundle_version,0,quote_asset,item.extraction_identity_sha256),1)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    expected:=json_build_object('schema_name','investment.staged-o16-unit-evidence-bundle','schema_version',1,
        'tenant_id',p_unit.tenant_id,'evidence_bundle_id',p_unit.evidence_bundle_id,
        'evidence_bundle_version',p_unit.evidence_bundle_version,'items',json_build_array(json_build_object('ordinal',0,'item_sha256',item.item_sha256)));
    IF bundle.manifest_bytes IS DISTINCT FROM dayu_platform.encode_pg_retained_json_value_v1(expected,1)
       OR p_unit.evidence_bundle_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
           'DAYU_STAGED_O16_UNIT_EVIDENCE_BUNDLE_V1',bundle.manifest_bytes) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    sources:=dayu_platform.firstunique_pg_retained_roster_v1(ARRAY[
        dayu_platform.binding_pg_retained_source_v1(p_ref,'INPUT_SNAPSHOT',0),
        dayu_platform.binding_pg_retained_source_v1(market_identity,'INPUT_SNAPSHOT',1),
        dayu_platform.binding_pg_retained_source_v1(p_mark,'INPUT_SNAPSHOT',2),
        dayu_platform.binding_pg_retained_source_v1(p_ref,'INPUT_SNAPSHOT',3)]);
    input_snapshot_sources:=dayu_platform._staged_o16_baseline_source_set_v1(p_unit.tenant_id,
        ARRAY[json_build_object('kind','FIELD','name','input_snapshot_sources')],sources);
    unit_source_evidence:=dayu_platform._staged_o16_baseline_source_set_v1(p_unit.tenant_id,
        ARRAY[json_build_object('kind','FIELD','name','units'),json_build_object('kind','INDEX','ordinal',p_unit.unit_ordinal),
              json_build_object('kind','FIELD','name','source_evidence')],sources);
    unit_population:=json_build_object('data_snapshot',data_key,'market_event_snapshot',event_key,
        'input_snapshot',json_build_array(snapshot.input_snapshot_id,snapshot.input_snapshot_version,snapshot.input_snapshot_sha256),
        'valuation_snapshot',json_build_array(p_unit.valuation_snapshot_id,p_unit.valuation_snapshot_version,p_unit.valuation_snapshot_sha256),
        'evidence_bundle',json_build_array(p_unit.evidence_bundle_id,p_unit.evidence_bundle_version,p_unit.evidence_bundle_sha256),
        'evidence_item_sha256',item.item_sha256);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_platform._read_staged_o16_unit_sources_v1(dayu_platform.quant_experiment_units,json,character,json,character,json)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_staged_o16_unit_sources_v1(dayu_platform.quant_experiment_units,json,character,json,character,json)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;


-- 以原 Q12 和指定的同臂 Q14 解开本单元市场证据。缺价单元只走已证明的缺失分支。
CREATE FUNCTION dayu_platform._read_o16_unit_market_evidence_v1(
    p_unit dayu_platform.quant_experiment_units,p_slot uuid
) RETURNS TABLE (reference_observation json,mark_selection json,reference_selection json,knowledge json,
    mark_price_minor numeric,reference_price_minor numeric,historical_instrument json,
    market_sources json[],session_schedule_artifact json,
    input_snapshot_sources json,unit_source_evidence json,unit_population json)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    ref record;
    mark record;
    evidence record;
    invalid constant text:='O16_UNIT_MARKET_EVIDENCE_INVALID';
BEGIN
    SELECT * INTO STRICT ref FROM dayu_platform._read_o16_r21_prior_close_v1(
        p_unit.tenant_id,p_unit.unit_id,p_unit.unit_version,p_unit.unit_sha256,p_slot);
    SELECT * INTO STRICT mark FROM dayu_platform._read_o16_r21_valuation_marks_v1(
        p_unit.tenant_id,p_unit.unit_id,p_unit.unit_version,p_unit.unit_sha256);
    historical_instrument:=mark.selected_quote->'instrument';
    IF mark.security_id IS DISTINCT FROM p_unit.security_id OR ref.security_id IS DISTINCT FROM p_unit.security_id
       OR mark.market_knowledge::jsonb IS DISTINCT FROM ref.market_knowledge::jsonb
       OR (p_slot IS NOT NULL AND (ref.selected_quote->'instrument')::jsonb IS DISTINCT FROM historical_instrument::jsonb)
       OR ref.reference_observation->>'kind' IS DISTINCT FROM (CASE WHEN p_slot IS NULL THEN 'MISSING' ELSE 'VALUE' END) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT evidence FROM dayu_platform._read_staged_o16_unit_sources_v1(p_unit,
        ref.market_artifact,ref.data_snapshot_sha256,mark.market_artifact,mark.valuation_snapshot_sha256,ref.market_knowledge);
    reference_observation:=ref.reference_observation;
    mark_selection:=json_build_object('source',mark.market_artifact,'record_ordinal',mark.quote_ordinal,
        'purpose','MARK','security_id',p_unit.security_id);
    PERFORM dayu_platform._rr_t_quoteselectionv1_56413326(mark_selection);
    IF p_slot IS NOT NULL THEN
        reference_selection:=json_build_object('source',ref.market_artifact,'record_ordinal',ref.selected_quote->'ordinal',
            'purpose','OFFICIAL_UNADJUSTED_CLOSE','security_id',p_unit.security_id);
        PERFORM dayu_platform._rr_t_quoteselectionv1_56413326(reference_selection);
    END IF;
    knowledge:=ref.market_knowledge;
    mark_price_minor:=mark.mark_price_minor;
    reference_price_minor:=ref.reference_price_minor;
    market_sources:=ARRAY[
        dayu_platform.binding_pg_retained_source_v1(mark.market_artifact,'MARKET_PRICE',0),
        dayu_platform.binding_pg_retained_source_v1(ref.market_artifact,'MARKET_PRICE',1)]
        ||ARRAY(SELECT value FROM json_array_elements(mark.market_source_refs) WITH ORDINALITY s ORDER BY s.ordinality)
        ||ARRAY(SELECT value FROM json_array_elements(ref.market_source_refs) WITH ORDINALITY s ORDER BY s.ordinality);
    session_schedule_artifact:=ref.session_schedule_artifact;
    input_snapshot_sources:=evidence.input_snapshot_sources;
    unit_source_evidence:=evidence.unit_source_evidence;
    unit_population:=evidence.unit_population;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_platform._read_o16_unit_market_evidence_v1(dayu_platform.quant_experiment_units,uuid)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_o16_unit_market_evidence_v1(dayu_platform.quant_experiment_units,uuid)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- 保留单元缺失证明入口。原资格和 Q03–Q08 校验共用市场证据读取器。
CREATE FUNCTION dayu_platform._read_o16_reference_absence_evidence_v1(
    p_tenant uuid,p_unit uuid,p_unit_version bigint,p_unit_sha character
) RETURNS TABLE (reference_observation json,mark_selection json,input_snapshot_sources json,
    unit_source_evidence json,unit_population json)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    unit dayu_platform.quant_experiment_units%ROWTYPE;
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR p_tenant IS NULL
       OR current_setting('app.tenant_id',true) IS DISTINCT FROM p_tenant::text
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin' OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='O16_R21_REFERENCE_REQUIRES_REPEATABLE_READ';
    END IF;
    SELECT u.* INTO STRICT unit FROM dayu_platform.quant_experiment_units u
    WHERE (u.tenant_id,u.unit_id,u.unit_version,u.unit_sha256)=(p_tenant,p_unit,p_unit_version,p_unit_sha);
    RETURN QUERY SELECT e.reference_observation,e.mark_selection,e.input_snapshot_sources,e.unit_source_evidence,e.unit_population
    FROM dayu_platform._read_o16_unit_market_evidence_v1(unit,NULL) e;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_REFERENCE_ABSENCE_EVIDENCE_INVALID';
END;
$body$;
ALTER FUNCTION dayu_platform._read_o16_reference_absence_evidence_v1(uuid,uuid,bigint,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_o16_reference_absence_evidence_v1(uuid,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- 保留 C13 顺序，逐证券绑定已封存 W01/QP。封装完整后一次返回本臂证据。
CREATE FUNCTION dayu_platform._read_o16_cohort_market_evidence_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_batch uuid,p_batch_version bigint,p_batch_sha character,p_arm text
) RETURNS TABLE (units json,knowledge json,input_snapshot_sources json,market_sources json,
    native_policy dayu_platform.quant_policy_snapshots)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    cohort record;
    member dayu_platform.quant_experiment_units%ROWTYPE;
    slot_id uuid;
    unit_policy json;
    weight json;
    e record;
    members json[]:=ARRAY[]::json[];
    snapshot_roster json[]:=ARRAY[]::json[];
    market_roster json[]:=ARRAY[]::json[];
    invalid constant text:='O16_COHORT_MARKET_EVIDENCE_INVALID';
BEGIN
    SELECT * INTO STRICT cohort FROM dayu_platform._read_o16_baseline_cohort_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha);
    native_policy:=cohort.policy;
    IF (p_arm IN ('Q0','A1','A2')) IS NOT TRUE THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    FOREACH member IN ARRAY cohort.members LOOP
        slot_id:=NULL;
        IF member.eligibility_result='ELIGIBLE' THEN
            SELECT s.decision_slot_id INTO STRICT slot_id FROM unnest(cohort.slots) s
            WHERE (s.unit_id,s.unit_version,s.unit_sha256,s.arm_code)
                =(member.unit_id,member.unit_version,member.unit_sha256,p_arm);
        END IF;
        SELECT u.value,w.value INTO STRICT unit_policy,weight
        FROM json_array_elements(cohort.unit_policy_document->'unit_policies') u
        JOIN json_array_elements(cohort.weight_document->'strategy_weight_plan') w
          ON (w.value->>'security_id')::uuid=(u.value->>'security_id')::uuid
        WHERE (u.value->>'security_id')::uuid=member.security_id;
        SELECT * INTO STRICT e FROM dayu_platform._read_o16_unit_market_evidence_v1(member,slot_id);
        IF e.historical_instrument::jsonb IS DISTINCT FROM (unit_policy->'historical_instrument')::jsonb
           OR (knowledge IS NOT NULL AND e.knowledge::jsonb IS DISTINCT FROM knowledge::jsonb) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        knowledge:=e.knowledge;
        members:=array_append(members,json_build_object('ordinal',member.unit_ordinal,
            'unit',dayu_platform._encode_o16_opening_physical_row_v1(12,to_json(member)),
            'slot_id',slot_id,'declared_weight',weight,'lot_size',unit_policy->'lot_size',
            'historical_instrument',unit_policy->'historical_instrument','execution_instrument',unit_policy->'execution_instrument',
            'mark',e.mark_selection,'mark_price_minor',e.mark_price_minor,'reference',CASE WHEN slot_id IS NULL
                THEN json_build_object('kind','NONE') ELSE json_build_object('kind','VALUE','value',e.reference_selection) END,
            'reference_price_minor',e.reference_price_minor,'reference_observation',e.reference_observation,
            'source_evidence',e.unit_source_evidence,'source_population',e.unit_population));
        snapshot_roster:=snapshot_roster||ARRAY(
            SELECT value FROM json_array_elements(e.input_snapshot_sources->'sources') WITH ORDINALITY s ORDER BY s.ordinality);
        market_roster:=market_roster||e.market_sources||ARRAY[
            dayu_platform.binding_pg_retained_source_v1(unit_policy->'execution_instrument'->'source','INSTRUMENT',0),
            dayu_platform.binding_pg_retained_source_v1(e.session_schedule_artifact,'CALENDAR',0)];
    END LOOP;
    units:=to_json(members);
    input_snapshot_sources:=dayu_platform._staged_o16_baseline_source_set_v1(p_tenant,
        ARRAY[json_build_object('kind','FIELD','name','input_snapshot_sources')],
        dayu_platform.firstunique_pg_retained_roster_v1(snapshot_roster));
    market_sources:=dayu_platform._staged_o16_baseline_source_set_v1(p_tenant,
        ARRAY[json_build_object('kind','FIELD','name','market_sources')],
        dayu_platform.firstunique_pg_retained_roster_v1(market_roster));
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_platform._read_o16_cohort_market_evidence_v1(uuid,uuid,bigint,character,uuid,bigint,character,text)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_o16_cohort_market_evidence_v1(uuid,uuid,bigint,character,uuid,bigint,character,text)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
