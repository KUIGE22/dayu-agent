-- 隔离 O16 捕获用的原生列清单，来自固定 P1 bootstrap 的实际物理列序。
CREATE FUNCTION dayu_platform._o16_opening_row_layout_v1(p_table integer)
RETURNS text[] LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on AS $body$
BEGIN
    CASE p_table
        WHEN 10 THEN RETURN ARRAY[
            ARRAY['tenant_id','uuid','false'],
            ARRAY['experiment_id','uuid','false'],
            ARRAY['experiment_version','bigint','false'],
            ARRAY['experiment_config_sha256','char(64)','false'],
            ARRAY['policy_snapshot_id','uuid','false'],
            ARRAY['policy_snapshot_version','bigint','false'],
            ARRAY['policy_snapshot_sha256','char(64)','false'],
            ARRAY['cost_base_currency','char(3)','false'],
            ARRAY['eligibility_sha256','char(64)','false'],
            ARRAY['assignment_mode','varchar(24)','false'],
            ARRAY['horizon_id','varchar(48)','false'],
            ARRAY['minimum_window_seconds','bigint','false'],
            ARRAY['stop_policy_sha256','char(64)','false'],
            ARRAY['cost_allocation_policy_version','bigint','false'],
            ARRAY['cost_allocation_policy_sha256','char(64)','false'],
            ARRAY['cost_recipient_manifest_sha256','char(64)','false'],
            ARRAY['shared_pool_recipient_id','uuid','false'],
            ARRAY['shared_pool_recipient_sha256','char(64)','false'],
            ARRAY['shared_pool_weight_ppm','integer','false'],
            ARRAY['positive_cost_weight_recipient_count','integer','false'],
            ARRAY['frozen_materialized_unit_count','integer','true'],
            ARRAY['frozen_materialized_unit_manifest_root_sha256','char(64)','true'],
            ARRAY['state','varchar(12)','false'],
            ARRAY['row_version','bigint','false'],
            ARRAY['created_at','timestamptz','false'],
            ARRAY['sealed_at','timestamptz','true']
        ];
        WHEN 11 THEN RETURN ARRAY[
            ARRAY['tenant_id','uuid','false'],
            ARRAY['experiment_id','uuid','false'],
            ARRAY['experiment_version','bigint','false'],
            ARRAY['experiment_config_sha256','char(64)','false'],
            ARRAY['arm_id','uuid','false'],
            ARRAY['arm_code','varchar(2)','false'],
            ARRAY['treatment_policy_sha256','char(64)','false'],
            ARRAY['cost_allocation_weight_ppm','integer','false'],
            ARRAY['cost_recipient_sha256','char(64)','false'],
            ARRAY['created_at','timestamptz','false']
        ];
        WHEN 12 THEN RETURN ARRAY[
            ARRAY['tenant_id','uuid','false'],
            ARRAY['experiment_id','uuid','false'],
            ARRAY['experiment_version','bigint','false'],
            ARRAY['experiment_config_sha256','char(64)','false'],
            ARRAY['decision_batch_id','uuid','false'],
            ARRAY['decision_batch_version','bigint','false'],
            ARRAY['decision_batch_sha256','char(64)','false'],
            ARRAY['unit_id','uuid','false'],
            ARRAY['unit_version','bigint','false'],
            ARRAY['unit_sha256','char(64)','false'],
            ARRAY['candidate_id','uuid','false'],
            ARRAY['security_id','uuid','false'],
            ARRAY['input_snapshot_id','uuid','false'],
            ARRAY['input_snapshot_version','bigint','false'],
            ARRAY['input_snapshot_sha256','char(64)','false'],
            ARRAY['valuation_snapshot_id','uuid','false'],
            ARRAY['valuation_snapshot_version','bigint','false'],
            ARRAY['valuation_snapshot_sha256','char(64)','false'],
            ARRAY['market_event_snapshot_id','uuid','false'],
            ARRAY['market_event_snapshot_version','bigint','false'],
            ARRAY['market_event_snapshot_sha256','char(64)','false'],
            ARRAY['evidence_bundle_id','uuid','false'],
            ARRAY['evidence_bundle_version','bigint','false'],
            ARRAY['evidence_bundle_sha256','char(64)','false'],
            ARRAY['policy_snapshot_id','uuid','false'],
            ARRAY['policy_snapshot_version','bigint','false'],
            ARRAY['policy_snapshot_sha256','char(64)','false'],
            ARRAY['unit_ordinal','integer','false'],
            ARRAY['horizon_id','varchar(48)','false'],
            ARRAY['unit_state','varchar(16)','false'],
            ARRAY['eligibility_result','varchar(12)','true'],
            ARRAY['ineligible_reason','varchar(48)','true'],
            ARRAY['eligibility_policy_version','bigint','true'],
            ARRAY['eligibility_policy_sha256','char(64)','true'],
            ARRAY['eligibility_input_sha256','char(64)','true'],
            ARRAY['eligibility_receipt_id','uuid','true'],
            ARRAY['eligibility_receipt_version','bigint','true'],
            ARRAY['eligibility_receipt_sha256','char(64)','true'],
            ARRAY['last_transition_source_kind','varchar(32)','false'],
            ARRAY['transition_source_manifest_sha256','char(64)','false'],
            ARRAY['row_version','bigint','false'],
            ARRAY['created_at','timestamptz','false'],
            ARRAY['evaluated_at','timestamptz','true']
        ];
        WHEN 13 THEN RETURN ARRAY[
            ARRAY['tenant_id','uuid','false'],
            ARRAY['experiment_id','uuid','false'],
            ARRAY['experiment_version','bigint','false'],
            ARRAY['experiment_config_sha256','char(64)','false'],
            ARRAY['decision_batch_id','uuid','false'],
            ARRAY['decision_batch_version','bigint','false'],
            ARRAY['decision_batch_sha256','char(64)','false'],
            ARRAY['expected_unit_count','integer','false'],
            ARRAY['eligible_unit_count','integer','false'],
            ARRAY['ineligible_unit_count','integer','false'],
            ARRAY['expected_slot_count','integer','false'],
            ARRAY['unit_manifest_root_sha256','char(64)','false'],
            ARRAY['slot_manifest_root_sha256','char(64)','false'],
            ARRAY['batch_cutoff_at','timestamptz','false'],
            ARRAY['input_state','varchar(20)','false'],
            ARRAY['execution_state','varchar(24)','false'],
            ARRAY['execution_failure_code','varchar(64)','true'],
            ARRAY['ineligible_finalization_state','varchar(8)','false'],
            ARRAY['ineligible_expected_treatment_count','integer','false'],
            ARRAY['ineligible_expected_proposal_line_count','integer','false'],
            ARRAY['ineligible_treatment_root_sha256','char(64)','true'],
            ARRAY['ineligible_proposal_line_root_sha256','char(64)','true'],
            ARRAY['ineligible_finalization_receipt_id','uuid','true'],
            ARRAY['ineligible_finalization_receipt_version','bigint','true'],
            ARRAY['ineligible_finalization_receipt_sha256','char(64)','true'],
            ARRAY['ineligible_finalized_at','timestamptz','true'],
            ARRAY['input_row_version','bigint','false'],
            ARRAY['execution_row_version','bigint','false'],
            ARRAY['ineligible_finalization_row_version','bigint','false'],
            ARRAY['created_at','timestamptz','false'],
            ARRAY['sealed_at','timestamptz','true'],
            ARRAY['execution_closed_at','timestamptz','true']
        ];
        WHEN 15 THEN RETURN ARRAY[
            ARRAY['tenant_id','uuid','false'],
            ARRAY['experiment_id','uuid','false'],
            ARRAY['experiment_version','bigint','false'],
            ARRAY['experiment_config_sha256','char(64)','false'],
            ARRAY['arm_id','uuid','false'],
            ARRAY['arm_code','varchar(2)','false'],
            ARRAY['portfolio_id','uuid','false'],
            ARRAY['portfolio_version','bigint','false'],
            ARRAY['portfolio_sha256','char(64)','false'],
            ARRAY['base_currency','char(3)','false'],
            ARRAY['funding_artifact_id','uuid','false'],
            ARRAY['funding_artifact_version','bigint','false'],
            ARRAY['funding_artifact_content_sha256','char(64)','false'],
            ARRAY['funding_schema_name','varchar(96)','false'],
            ARRAY['funding_schema_version','integer','false'],
            ARRAY['funding_artifact_state','varchar(8)','false'],
            ARRAY['opening_manifest_sha256','char(64)','false'],
            ARRAY['opening_artifact_id','uuid','false'],
            ARRAY['opening_artifact_version','bigint','false'],
            ARRAY['opening_artifact_content_sha256','char(64)','false'],
            ARRAY['opening_schema_name','varchar(96)','false'],
            ARRAY['opening_schema_version','integer','false'],
            ARRAY['opening_artifact_state','varchar(8)','false'],
            ARRAY['head_economic_commit_ordinal','bigint','false'],
            ARRAY['head_economic_manifest_root_sha256','char(64)','false'],
            ARRAY['head_economic_commit_sha256','char(64)','false'],
            ARRAY['state','varchar(12)','false'],
            ARRAY['row_version','bigint','false'],
            ARRAY['created_at','timestamptz','false']
        ];
        WHEN 16 THEN RETURN ARRAY[
            ARRAY['tenant_id','uuid','false'],
            ARRAY['experiment_id','uuid','false'],
            ARRAY['experiment_version','bigint','false'],
            ARRAY['experiment_config_sha256','char(64)','false'],
            ARRAY['arm_id','uuid','false'],
            ARRAY['arm_code','varchar(2)','false'],
            ARRAY['portfolio_id','uuid','false'],
            ARRAY['portfolio_version','bigint','false'],
            ARRAY['portfolio_sha256','char(64)','false'],
            ARRAY['cash_account_id','uuid','false'],
            ARRAY['currency','char(3)','false'],
            ARRAY['creation_origin','varchar(12)','false'],
            ARRAY['created_decision_batch_id','uuid','true'],
            ARRAY['created_decision_batch_version','bigint','true'],
            ARRAY['created_decision_batch_sha256','char(64)','true'],
            ARRAY['created_unit_id','uuid','true'],
            ARRAY['created_unit_version','bigint','true'],
            ARRAY['created_unit_sha256','char(64)','true'],
            ARRAY['created_candidate_id','uuid','true'],
            ARRAY['created_security_id','uuid','true'],
            ARRAY['created_execution_window_id','uuid','true'],
            ARRAY['created_effect_kind','varchar(24)','true'],
            ARRAY['created_effect_ordinal','integer','true'],
            ARRAY['created_effect_bundle_id','uuid','true'],
            ARRAY['created_effect_bundle_version','bigint','true'],
            ARRAY['created_effect_bundle_sha256','char(64)','true'],
            ARRAY['last_decision_batch_id','uuid','true'],
            ARRAY['last_decision_batch_version','bigint','true'],
            ARRAY['last_decision_batch_sha256','char(64)','true'],
            ARRAY['last_unit_id','uuid','true'],
            ARRAY['last_unit_version','bigint','true'],
            ARRAY['last_unit_sha256','char(64)','true'],
            ARRAY['last_candidate_id','uuid','true'],
            ARRAY['last_security_id','uuid','true'],
            ARRAY['last_execution_window_id','uuid','true'],
            ARRAY['last_effect_kind','varchar(24)','true'],
            ARRAY['last_effect_ordinal','integer','true'],
            ARRAY['last_effect_bundle_id','uuid','true'],
            ARRAY['last_effect_bundle_version','bigint','true'],
            ARRAY['last_effect_bundle_sha256','char(64)','true'],
            ARRAY['balance_minor','numeric(38,0)','false'],
            ARRAY['reserved_minor','numeric(38,0)','false'],
            ARRAY['ledger_cursor','bigint','false'],
            ARRAY['projection_sha256','char(64)','false'],
            ARRAY['row_version','bigint','false'],
            ARRAY['created_at','timestamptz','false']
        ];
        WHEN 17 THEN RETURN ARRAY[
            ARRAY['tenant_id','uuid','false'],
            ARRAY['experiment_id','uuid','false'],
            ARRAY['experiment_version','bigint','false'],
            ARRAY['experiment_config_sha256','char(64)','false'],
            ARRAY['arm_id','uuid','false'],
            ARRAY['arm_code','varchar(2)','false'],
            ARRAY['portfolio_id','uuid','false'],
            ARRAY['portfolio_version','bigint','false'],
            ARRAY['portfolio_sha256','char(64)','false'],
            ARRAY['lot_id','uuid','false'],
            ARRAY['security_id','uuid','false'],
            ARRAY['acquired_market_date','date','false'],
            ARRAY['creation_origin','varchar(12)','false'],
            ARRAY['created_decision_batch_id','uuid','true'],
            ARRAY['created_decision_batch_version','bigint','true'],
            ARRAY['created_decision_batch_sha256','char(64)','true'],
            ARRAY['created_unit_id','uuid','true'],
            ARRAY['created_unit_version','bigint','true'],
            ARRAY['created_unit_sha256','char(64)','true'],
            ARRAY['created_candidate_id','uuid','true'],
            ARRAY['created_security_id','uuid','true'],
            ARRAY['created_execution_window_id','uuid','true'],
            ARRAY['created_effect_kind','varchar(24)','true'],
            ARRAY['created_effect_ordinal','integer','true'],
            ARRAY['created_effect_bundle_id','uuid','true'],
            ARRAY['created_effect_bundle_version','bigint','true'],
            ARRAY['created_effect_bundle_sha256','char(64)','true'],
            ARRAY['last_decision_batch_id','uuid','true'],
            ARRAY['last_decision_batch_version','bigint','true'],
            ARRAY['last_decision_batch_sha256','char(64)','true'],
            ARRAY['last_unit_id','uuid','true'],
            ARRAY['last_unit_version','bigint','true'],
            ARRAY['last_unit_sha256','char(64)','true'],
            ARRAY['last_candidate_id','uuid','true'],
            ARRAY['last_security_id','uuid','true'],
            ARRAY['last_execution_window_id','uuid','true'],
            ARRAY['last_effect_kind','varchar(24)','true'],
            ARRAY['last_effect_ordinal','integer','true'],
            ARRAY['last_effect_bundle_id','uuid','true'],
            ARRAY['last_effect_bundle_version','bigint','true'],
            ARRAY['last_effect_bundle_sha256','char(64)','true'],
            ARRAY['creating_order_id','uuid','true'],
            ARRAY['creating_order_version','bigint','true'],
            ARRAY['creating_order_sha256','char(64)','true'],
            ARRAY['creating_fill_id','uuid','true'],
            ARRAY['creating_fill_ordinal','integer','true'],
            ARRAY['creating_fill_sha256','char(64)','true'],
            ARRAY['quantity','numeric(38,0)','false'],
            ARRAY['settled_quantity','numeric(38,0)','false'],
            ARRAY['reserved_quantity','numeric(38,0)','false'],
            ARRAY['unit_cost_minor','numeric(38,0)','false'],
            ARRAY['currency','char(3)','false'],
            ARRAY['lot_creation_sha256','char(64)','false'],
            ARRAY['projection_sha256','char(64)','false'],
            ARRAY['row_version','bigint','false'],
            ARRAY['created_at','timestamptz','false']
        ];
        WHEN 19 THEN RETURN ARRAY[
            ARRAY['tenant_id','uuid','false'],
            ARRAY['experiment_id','uuid','false'],
            ARRAY['experiment_version','bigint','false'],
            ARRAY['experiment_config_sha256','char(64)','false'],
            ARRAY['arm_id','uuid','false'],
            ARRAY['arm_code','varchar(2)','false'],
            ARRAY['portfolio_id','uuid','false'],
            ARRAY['portfolio_version','bigint','false'],
            ARRAY['portfolio_sha256','char(64)','false'],
            ARRAY['ledger_transaction_id','uuid','false'],
            ARRAY['transaction_version','bigint','false'],
            ARRAY['transaction_fingerprint','char(64)','false'],
            ARRAY['economic_commit_ordinal','bigint','false'],
            ARRAY['economic_manifest_root_sha256','char(64)','false'],
            ARRAY['economic_commit_sha256','char(64)','false'],
            ARRAY['economic_transaction_ordinal','integer','false'],
            ARRAY['transaction_kind','varchar(24)','false'],
            ARRAY['transaction_amount_minor','numeric(38,0)','false'],
            ARRAY['reverse_of_transaction_id','uuid','true'],
            ARRAY['reverse_of_version','bigint','true'],
            ARRAY['reverse_of_fingerprint','char(64)','true'],
            ARRAY['effect_decision_batch_id','uuid','true'],
            ARRAY['effect_decision_batch_version','bigint','true'],
            ARRAY['effect_decision_batch_sha256','char(64)','true'],
            ARRAY['effect_unit_id','uuid','true'],
            ARRAY['effect_unit_version','bigint','true'],
            ARRAY['effect_unit_sha256','char(64)','true'],
            ARRAY['effect_candidate_id','uuid','true'],
            ARRAY['effect_security_id','uuid','true'],
            ARRAY['effect_execution_window_id','uuid','true'],
            ARRAY['effect_effect_kind','varchar(24)','true'],
            ARRAY['effect_effect_ordinal','integer','true'],
            ARRAY['effect_effect_bundle_id','uuid','true'],
            ARRAY['effect_effect_bundle_version','bigint','true'],
            ARRAY['effect_effect_bundle_sha256','char(64)','true'],
            ARRAY['currency','char(3)','false'],
            ARRAY['security_id','uuid','true'],
            ARRAY['created_at','timestamptz','false']
        ];
        WHEN 20 THEN RETURN ARRAY[
            ARRAY['tenant_id','uuid','false'],
            ARRAY['experiment_id','uuid','false'],
            ARRAY['experiment_version','bigint','false'],
            ARRAY['experiment_config_sha256','char(64)','false'],
            ARRAY['arm_id','uuid','false'],
            ARRAY['arm_code','varchar(2)','false'],
            ARRAY['portfolio_id','uuid','false'],
            ARRAY['portfolio_version','bigint','false'],
            ARRAY['portfolio_sha256','char(64)','false'],
            ARRAY['ledger_transaction_id','uuid','false'],
            ARRAY['transaction_version','bigint','false'],
            ARRAY['transaction_fingerprint','char(64)','false'],
            ARRAY['posting_ordinal','integer','false'],
            ARRAY['account_kind','varchar(32)','false'],
            ARRAY['cash_account_id','uuid','true'],
            ARRAY['cash_currency','char(3)','true'],
            ARRAY['position_lot_id','uuid','true'],
            ARRAY['position_security_id','uuid','true'],
            ARRAY['position_lot_creation_sha256','char(64)','true'],
            ARRAY['reservation_decision_batch_id','uuid','true'],
            ARRAY['reservation_decision_batch_version','bigint','true'],
            ARRAY['reservation_decision_batch_sha256','char(64)','true'],
            ARRAY['reservation_unit_id','uuid','true'],
            ARRAY['reservation_unit_version','bigint','true'],
            ARRAY['reservation_unit_sha256','char(64)','true'],
            ARRAY['reservation_candidate_id','uuid','true'],
            ARRAY['reservation_security_id','uuid','true'],
            ARRAY['reservation_execution_window_id','uuid','true'],
            ARRAY['reservation_id','uuid','true'],
            ARRAY['reservation_effect_key_sha256','char(64)','true'],
            ARRAY['reservation_purpose','varchar(32)','true'],
            ARRAY['reservation_resource_kind','varchar(8)','true'],
            ARRAY['reservation_cash_account_id','uuid','true'],
            ARRAY['reservation_cash_currency','char(3)','true'],
            ARRAY['reservation_position_lot_id','uuid','true'],
            ARRAY['reservation_position_security_id','uuid','true'],
            ARRAY['reservation_position_lot_creation_sha256','char(64)','true'],
            ARRAY['reservation_resource_identity_sha256','char(64)','true'],
            ARRAY['reservation_creation_sha256','char(64)','true'],
            ARRAY['obligation_decision_batch_id','uuid','true'],
            ARRAY['obligation_decision_batch_version','bigint','true'],
            ARRAY['obligation_decision_batch_sha256','char(64)','true'],
            ARRAY['obligation_unit_id','uuid','true'],
            ARRAY['obligation_unit_version','bigint','true'],
            ARRAY['obligation_unit_sha256','char(64)','true'],
            ARRAY['obligation_candidate_id','uuid','true'],
            ARRAY['obligation_security_id','uuid','true'],
            ARRAY['obligation_execution_window_id','uuid','true'],
            ARRAY['obligation_order_id','uuid','true'],
            ARRAY['obligation_order_version','bigint','true'],
            ARRAY['obligation_order_sha256','char(64)','true'],
            ARRAY['obligation_fill_id','uuid','true'],
            ARRAY['obligation_fill_ordinal','integer','true'],
            ARRAY['obligation_fill_sha256','char(64)','true'],
            ARRAY['settlement_obligation_id','uuid','true'],
            ARRAY['obligation_lot_id','uuid','true'],
            ARRAY['obligation_lot_creation_sha256','char(64)','true'],
            ARRAY['obligation_lot_projection_receipt_id','uuid','true'],
            ARRAY['obligation_lot_projection_receipt_version','bigint','true'],
            ARRAY['obligation_lot_observed_row_version','bigint','true'],
            ARRAY['obligation_lot_observed_projection_sha256','char(64)','true'],
            ARRAY['obligation_lot_projection_receipt_sha256','char(64)','true'],
            ARRAY['system_account_code','varchar(32)','true'],
            ARRAY['debit','numeric(38,12)','false'],
            ARRAY['credit','numeric(38,12)','false'],
            ARRAY['currency','char(3)','false'],
            ARRAY['security_id','uuid','true'],
            ARRAY['posting_sha256','char(64)','false'],
            ARRAY['created_at','timestamptz','false']
        ];
        WHEN 74 THEN RETURN ARRAY[
            ARRAY['tenant_id','uuid','false'],
            ARRAY['experiment_id','uuid','false'],
            ARRAY['experiment_version','bigint','false'],
            ARRAY['experiment_config_sha256','char(64)','false'],
            ARRAY['arm_id','uuid','false'],
            ARRAY['arm_code','varchar(2)','false'],
            ARRAY['portfolio_id','uuid','false'],
            ARRAY['portfolio_version','bigint','false'],
            ARRAY['portfolio_sha256','char(64)','false'],
            ARRAY['projection_receipt_id','uuid','false'],
            ARRAY['projection_receipt_version','bigint','false'],
            ARRAY['subject_kind','varchar(16)','false'],
            ARRAY['economic_operation_key_sha256','char(64)','false'],
            ARRAY['economic_commit_ordinal','bigint','false'],
            ARRAY['economic_manifest_root_sha256','char(64)','false'],
            ARRAY['economic_commit_sha256','char(64)','false'],
            ARRAY['authority_commit_ordinal','bigint','true'],
            ARRAY['authority_manifest_root_sha256','char(64)','true'],
            ARRAY['authority_commit_sha256','char(64)','true'],
            ARRAY['prior_commit_ordinal','bigint','true'],
            ARRAY['prior_manifest_root_sha256','char(64)','true'],
            ARRAY['prior_commit_sha256','char(64)','true'],
            ARRAY['economic_operation_kind','varchar(32)','true'],
            ARRAY['economic_business_manifest_sha256','char(64)','true'],
            ARRAY['observed_row_version','bigint','false'],
            ARRAY['observed_projection_sha256','char(64)','false'],
            ARRAY['lot_id','uuid','true'],
            ARRAY['lot_security_id','uuid','true'],
            ARRAY['lot_creation_sha256','char(64)','true'],
            ARRAY['reservation_decision_batch_id','uuid','true'],
            ARRAY['reservation_decision_batch_version','bigint','true'],
            ARRAY['reservation_decision_batch_sha256','char(64)','true'],
            ARRAY['reservation_unit_id','uuid','true'],
            ARRAY['reservation_unit_version','bigint','true'],
            ARRAY['reservation_unit_sha256','char(64)','true'],
            ARRAY['reservation_candidate_id','uuid','true'],
            ARRAY['reservation_security_id','uuid','true'],
            ARRAY['reservation_execution_window_id','uuid','true'],
            ARRAY['reservation_id','uuid','true'],
            ARRAY['reservation_effect_key_sha256','char(64)','true'],
            ARRAY['reservation_purpose','varchar(32)','true'],
            ARRAY['reservation_resource_kind','varchar(8)','true'],
            ARRAY['reservation_cash_account_id','uuid','true'],
            ARRAY['reservation_cash_currency','char(3)','true'],
            ARRAY['reservation_position_lot_id','uuid','true'],
            ARRAY['reservation_position_security_id','uuid','true'],
            ARRAY['reservation_position_lot_creation_sha256','char(64)','true'],
            ARRAY['reservation_resource_identity_sha256','char(64)','true'],
            ARRAY['reservation_creation_sha256','char(64)','true'],
            ARRAY['projection_receipt_sha256','char(64)','false'],
            ARRAY['observed_at','timestamptz','false'],
            ARRAY['created_at','timestamptz','false']
        ];
        ELSE RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_OPENING_PHYSICAL_CAPTURE_INVALID';
    END CASE;
END;
$body$;

CREATE FUNCTION dayu_platform._encode_o16_opening_physical_row_v1(p_table integer,p_native json)
RETURNS json LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' SET DateStyle='ISO, YMD' AS $body$
DECLARE
    layout constant text[]:=dayu_platform._o16_opening_row_layout_v1(p_table);
    p1_bootstrap_sha constant text:='9cd8d7321487a9b1e9c6697b9be7d25c3edb2bfefa5f2fe566688baea3e2a3a6';
    field text[];
    atom json;
    value json;
    text_value text;
    tag text;
    ordinal integer:=0;
    columns json[]:=ARRAY[]::json[];
    result json;
    invalid constant text:='O16_OPENING_PHYSICAL_CAPTURE_INVALID';
BEGIN
    IF json_typeof(p_native) IS DISTINCT FROM 'object' OR
       (SELECT count(*) FROM json_each(p_native)) IS DISTINCT FROM array_length(layout,1)::bigint THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOREACH field SLICE 1 IN ARRAY layout LOOP
        atom:=p_native->field[1];
        IF atom IS NULL OR (json_typeof(atom)='null' AND field[3]='false') THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        text_value:=p_native->>field[1];
        IF json_typeof(atom)='null' THEN
            value:=json_build_object('kind','NULL');
        ELSE
            tag:=CASE field[2] WHEN 'uuid' THEN 'UUID' WHEN 'bigint' THEN 'I64' WHEN 'integer' THEN 'I32'
                WHEN 'date' THEN 'DATE' WHEN 'timestamptz' THEN 'TIMESTAMPTZ'
                WHEN 'numeric(38,0)' THEN 'NUMERIC38_0' WHEN 'numeric(38,12)' THEN 'NUMERIC38_12'
                ELSE 'TEXT_UTF8' END;
            IF tag='TEXT_UTF8' THEN
                IF json_typeof(atom) IS DISTINCT FROM 'string' THEN
                    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
                END IF;
                value:=json_build_object('kind',tag,'utf8_base64',
                    replace(encode(convert_to(text_value,'UTF8'),'base64'),chr(10),''));
            ELSIF tag='NUMERIC38_12' THEN
                value:=json_build_object('kind',tag,'unscaled',trunc(text_value::numeric*1000000000000::numeric));
            ELSE
                IF tag='TIMESTAMPTZ' THEN
                    atom:=to_json(to_char(text_value::timestamptz AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'));
                END IF;
                value:=json_build_object('kind',tag,'value',atom);
            END IF;
        END IF;
        columns:=array_append(columns,json_build_object('ordinal',ordinal,'column_name',field[1],'value',value));
        ordinal:=ordinal+1;
    END LOOP;
    result:=json_build_object('table_ordinal',p_table,'columns',to_json(columns),
        'row_schema_binding_sha256',dayu_platform._economic_hash_v1_internal('DAYU_O16_OPENING_PHYSICAL_LAYOUT_V1',
            dayu_platform.encode_pg_retained_json_value_v1(json_build_array(p1_bootstrap_sha,p_table,to_json(layout)),1)));
    PERFORM dayu_platform._rr_t_physicalrowv1_9ce56353(result);
    RETURN result;
EXCEPTION WHEN data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._o16_opening_rowset_v1(p_table integer,p_rows json[])
RETURNS json LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on AS $body$
DECLARE
    body json;
    result json;
BEGIN
    IF p_rows IS NULL OR EXISTS (
        SELECT 1 FROM unnest(p_rows) r WHERE (r->>'table_ordinal')::integer IS DISTINCT FROM p_table
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_OPENING_PHYSICAL_CAPTURE_INVALID';
    END IF;
    body:=json_build_object('table_ordinal',p_table,'declared_count',cardinality(p_rows),'rows',to_json(p_rows));
    result:=json_build_object('table_ordinal',p_table,'declared_count',cardinality(p_rows),'rows',to_json(p_rows),
        'rows_root_sha256',dayu_platform._economic_hash_v1_internal('DAYU_O16_OPENING_ROWSET_V1',
            dayu_platform.encode_pg_retained_json_value_v1(body,1)));
    PERFORM dayu_platform._rr_t_wholerowsetv1_49baee82(result);
    RETURN result;
END;
$body$;

-- 创世承诺资金原件，开仓承诺引用该资金及账本计划的开仓原件。两类均使用原 O44 摘要域。
CREATE FUNCTION dayu_platform._o16_g02_economic_manifest_v1(
    p_authority dayu_platform.shadow_projection_receipts,p_artifact json,p_bytes bytea
) RETURNS json LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on AS $body$
DECLARE
    schema_name text;
    binding_sha text;
    commit_ordinal bigint;
    document json;
    invalid constant text:='O16_OPENING_ECONOMIC_MANIFEST_INVALID';
BEGIN
    CASE p_authority.economic_operation_kind
        WHEN 'ECONOMIC_GENESIS' THEN
            schema_name:='investment.shadow-funding-snapshot';
            binding_sha:='fd5e8b3b48f0bc688958c621db720cd6d60915506f0b6b7d14ae484aff11de87';
            commit_ordinal:=0;
        WHEN 'OPENING' THEN
            schema_name:='investment.shadow-opening-manifest';
            binding_sha:='b77bdae639945dabfcc4afdaadaf5224945a4fae0cf7013a8c4892a7d82dc852';
            commit_ordinal:=1;
        ELSE RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END CASE;
    IF p_bytes IS NULL OR p_authority.subject_kind IS DISTINCT FROM 'ECONOMIC_COMMIT'
       OR p_authority.economic_commit_ordinal IS DISTINCT FROM commit_ordinal
       OR p_artifact->>'tenant_id' IS DISTINCT FROM p_authority.tenant_id::text
       OR p_artifact->>'schema_name' IS DISTINCT FROM schema_name OR p_artifact->>'schema_version' IS DISTINCT FROM '1'
       OR p_authority.economic_business_manifest_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
           'DAYU_ECONOMIC_BUSINESS_MANIFEST_V1',p_bytes) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- 调用方已从 Q15 独立验证原 G02 工件、授权作用域、业务内容和账本对应关系。
    document:=dayu_platform.parse_pg_retained_canonical_document_v1(p_bytes);
    IF document->'header'->'schema'->>'schema_name' IS DISTINCT FROM schema_name
       OR document->'header'->'schema'->>'schema_version' IS DISTINCT FROM '1'
       OR document->'header'->'profile'->>'profile_binding_sha256' IS DISTINCT FROM binding_sha THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN json_build_object('schema',json_build_object('schema_name',schema_name,'schema_version',1),
        'semantic_schema_binding_sha256',binding_sha,'byte_length',octet_length(p_bytes),
        'raw_sha256',encode(sha256(p_bytes),'hex'),
        'canonical_bytes_base64',replace(encode(p_bytes,'base64'),chr(10),''));
END;
$body$;

CREATE FUNCTION dayu_platform._o16_opening_empty_rowsets_v1(p_tenant uuid,p_portfolio uuid,p_version bigint)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on AS $body$
DECLARE
    family record;
    result jsonb:='{}';
BEGIN
    -- 先证明整个组合无此类行，包括同一组合版本下任何其它批次或错误摘要。
    FOR family IN SELECT * FROM (VALUES
        ('reservations',18,EXISTS(SELECT 1 FROM dayu_platform.shadow_reservations
            WHERE (tenant_id,portfolio_id,portfolio_version)=(p_tenant,p_portfolio,p_version))),
        ('settlement_obligations',21,EXISTS(SELECT 1 FROM dayu_platform.shadow_settlement_obligations
            WHERE (tenant_id,portfolio_id,portfolio_version)=(p_tenant,p_portfolio,p_version))),
        ('settlement_events',75,EXISTS(SELECT 1 FROM dayu_platform.shadow_settlement_obligation_events
            WHERE (tenant_id,portfolio_id,portfolio_version)=(p_tenant,p_portfolio,p_version))),
        ('orders',44,EXISTS(SELECT 1 FROM dayu_platform.shadow_orders
            WHERE (tenant_id,portfolio_id,portfolio_version)=(p_tenant,p_portfolio,p_version))),
        ('admissions',43,EXISTS(SELECT 1 FROM dayu_platform.shadow_admission_receipts
            WHERE (tenant_id,portfolio_id,portfolio_version)=(p_tenant,p_portfolio,p_version))),
        ('reservation_memberships',73,EXISTS(SELECT 1 FROM dayu_platform.shadow_admission_reservation_memberships
            WHERE (tenant_id,portfolio_id,portfolio_version)=(p_tenant,p_portfolio,p_version))),
        ('order_events',45,EXISTS(SELECT 1 FROM dayu_platform.shadow_order_events
            WHERE (tenant_id,portfolio_id,portfolio_version)=(p_tenant,p_portfolio,p_version))),
        ('fills',46,EXISTS(SELECT 1 FROM dayu_platform.shadow_fills
            WHERE (tenant_id,portfolio_id,portfolio_version)=(p_tenant,p_portfolio,p_version))),
        ('fee_accruals',47,EXISTS(SELECT 1 FROM dayu_platform.shadow_fee_accruals
            WHERE (tenant_id,portfolio_id,portfolio_version)=(p_tenant,p_portfolio,p_version)))
    ) AS families(field_name,table_ordinal,present) LOOP
        IF family.present THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_OPENING_HISTORY_NOT_EMPTY',DETAIL=family.field_name;
        END IF;
        result:=result||jsonb_build_object(family.field_name,
            dayu_platform._o16_opening_rowset_v1(family.table_ordinal,ARRAY[]::json[]));
    END LOOP;
    RETURN result;
END;
$body$;

-- 仅在同一个所有者事务内从实际冻结范围读取。新布局和摘要域只绑定该私有来源阶段。
CREATE FUNCTION dayu_platform._capture_o16_portfolio_opening_physical_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_arm_id uuid,p_arm_code varchar,p_portfolio uuid,p_portfolio_version bigint,p_portfolio_sha character,
    p_policy dayu_platform.quant_policy_snapshots
) RETURNS TABLE (captured_at timestamptz,economic_head json,cash_accounts json,position_lots json,
    transactions json,postings json,projection_receipts json,genesis_authority json,opening_authority json,
    settlement_cash_account_id uuid,funding_artifact json,opening_artifact json,
    funding_bytes bytea,opening_bytes bytea,native_rowsets_root_sha256 character,
    genesis_manifest json,opening_manifest json,capture_document json,capture_bytes bytea)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' SET DateStyle='ISO, YMD' AS $body$
DECLARE
    settlement record;
    experiment dayu_platform.quant_experiments%ROWTYPE;
    arm dayu_platform.quant_experiment_arms%ROWTYPE;
    scope json;
    profile json;
    source_set json;
    sources json[];
    source_path json[]:=ARRAY[json_build_object('kind','FIELD','name','sources')];
    schema constant json:='{"schema_name":"investment.own-economic-capture","schema_version":1}';
    missing_families jsonb;
BEGIN
    SELECT * INTO STRICT settlement FROM dayu_platform._read_o16_verified_opening_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_arm_id,p_arm_code,
        p_portfolio,p_portfolio_version,p_portfolio_sha,p_policy);
    genesis_manifest:=dayu_platform._o16_g02_economic_manifest_v1(
        settlement.genesis_commit,settlement.funding_artifact,settlement.funding_bytes);
    opening_manifest:=dayu_platform._o16_g02_economic_manifest_v1(
        settlement.opening_commit,settlement.opening_artifact,settlement.opening_bytes);
    captured_at:=transaction_timestamp();
    economic_head:=dayu_platform._encode_o16_opening_physical_row_v1(15,to_json(settlement.portfolio));
    cash_accounts:=dayu_platform._o16_opening_rowset_v1(16,ARRAY[
        dayu_platform._encode_o16_opening_physical_row_v1(16,to_json(settlement.cash))]);
    position_lots:=dayu_platform._o16_opening_rowset_v1(17,ARRAY(
        SELECT dayu_platform._encode_o16_opening_physical_row_v1(17,to_json(l)) FROM unnest(settlement.position_lots) l ORDER BY l.lot_id));
    -- 事务与分录保留原经济事件序，Q74 全集按原物理主键排序。
    transactions:=dayu_platform._o16_opening_rowset_v1(19,ARRAY(
        SELECT dayu_platform._encode_o16_opening_physical_row_v1(19,to_json(t))
        FROM unnest(settlement.transactions) t ORDER BY t.economic_transaction_ordinal));
    postings:=dayu_platform._o16_opening_rowset_v1(20,ARRAY(
        SELECT dayu_platform._encode_o16_opening_physical_row_v1(20,to_json((settlement.postings)[i]))
        FROM generate_subscripts(settlement.postings,1) i ORDER BY i));
    projection_receipts:=dayu_platform._o16_opening_rowset_v1(74,ARRAY(
        SELECT dayu_platform._encode_o16_opening_physical_row_v1(74,to_json(r))
        FROM dayu_platform.shadow_projection_receipts r
        WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,r.arm_id,r.arm_code,
               r.portfolio_id,r.portfolio_version,r.portfolio_sha256)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,(settlement.portfolio).arm_id,(settlement.portfolio).arm_code,
               p_portfolio,p_portfolio_version,p_portfolio_sha)
        ORDER BY r.projection_receipt_id,r.projection_receipt_version));
    genesis_authority:=dayu_platform._encode_o16_opening_physical_row_v1(74,to_json(settlement.genesis_commit));
    opening_authority:=dayu_platform._encode_o16_opening_physical_row_v1(74,to_json(settlement.opening_commit));
    settlement_cash_account_id:=settlement.settlement_cash_account_id;
    funding_artifact:=settlement.funding_artifact;
    opening_artifact:=settlement.opening_artifact;
    funding_bytes:=settlement.funding_bytes;
    opening_bytes:=settlement.opening_bytes;
    native_rowsets_root_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_O16_OPENING_PHYSICAL_CAPTURE_V1',
        dayu_platform.encode_pg_retained_json_value_v1(json_build_array(economic_head,cash_accounts,position_lots,
            transactions,postings,projection_receipts),1));
    SELECT e.* INTO STRICT experiment FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha);
    SELECT a.* INTO STRICT arm FROM dayu_platform.quant_experiment_arms a
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,a.arm_id,a.arm_code)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_arm_id,p_arm_code);
    profile:=json_build_object('profile_name','OWN_ECONOMIC_CAPTURE_V1','profile_version',1,
        'profile_binding_sha256','c15740c470672341971ad9e5e8d8734fbb26cff8070e8055236766f619366665',
        'producer_configuration_sha256',dayu_platform._economic_hash_v1_internal('DAYU_STAGED_O16_CAPTURE_SCOPE_V1',
            dayu_platform.encode_pg_retained_json_value_v1(json_build_array(p_tenant,p_experiment,p_experiment_version,
                p_experiment_sha,p_arm_id,p_portfolio,p_portfolio_version,p_portfolio_sha),1)));
    scope:=json_build_object('tenant_id',p_tenant,'portfolio',economic_head,
        'experiment',dayu_platform._encode_o16_opening_physical_row_v1(10,to_json(experiment)),
        'arm',dayu_platform._encode_o16_opening_physical_row_v1(11,to_json(arm)));
    PERFORM dayu_platform._rr_t_economicscopev1_0431fa0d(scope);
    missing_families:=dayu_platform._o16_opening_empty_rowsets_v1(p_tenant,p_portfolio,p_portfolio_version);
    -- 创世无 Q19/Q20，原开仓读取已证明整个账本仅含 ordinal=1 的原始开仓交易和分录。
    sources:=ARRAY[dayu_platform.binding_pg_retained_source_v1(funding_artifact,'FUNDING',0),
                   dayu_platform.binding_pg_retained_source_v1(opening_artifact,'OPENING',1)];
    source_set:=json_build_object('declared_count',cardinality(sources),'sources',to_json(sources),'sources_root_sha256',
        dayu_platform._economic_hash_v1_internal('DAYU_WHOLE_SOURCE_SET_V1',
            dayu_platform.encode_pg_retained_json_value_v1(json_build_object('tenant_id',p_tenant,
                'enclosing_schema',schema,'field_path',to_json(source_path),'declared_count',cardinality(sources),
                'sources',to_json(sources)),1)));
    PERFORM dayu_platform.check_pg_retained_whole_source_set_v1(source_set,p_tenant,schema,source_path);
    capture_document:=(jsonb_build_object(
        'header',json_build_object('schema',schema,'tenant_id',p_tenant,'profile',profile),
        'scope',scope,'captured_at',to_char(captured_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
        'funding',funding_artifact,'opening',opening_artifact,'economic_head',economic_head,
        'cash_accounts',cash_accounts,'position_lots',position_lots,'projection_receipts',projection_receipts,
        'economic_commits',json_build_array(
            json_build_object('economic_commit_ordinal',0,'authority_receipt',genesis_authority,
                'complete_manifest',genesis_manifest,'transactions',dayu_platform._o16_opening_rowset_v1(19,ARRAY[]::json[]),
                'postings',dayu_platform._o16_opening_rowset_v1(20,ARRAY[]::json[]),'supporting_rows','[]'::json),
            json_build_object('economic_commit_ordinal',1,'authority_receipt',opening_authority,
                'complete_manifest',opening_manifest,'transactions',transactions,'postings',postings,
                'supporting_rows',json_build_array(cash_accounts,position_lots))),
        'supporting_rows','[]'::json,'sources',source_set)||missing_families)::json;
    PERFORM dayu_platform._rr_t_payloadheaderv1_8ccd490c(capture_document->'header');
    PERFORM dayu_platform._rr_t_timestampv1_4a121f84(capture_document->'captured_at');
    capture_bytes:=dayu_platform.encode_pg_retained_json_value_v1(capture_document,1);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_OPENING_PHYSICAL_CAPTURE_INVALID';
END;
$body$;

ALTER FUNCTION dayu_platform._capture_o16_portfolio_opening_physical_v1(uuid,uuid,bigint,character,uuid,varchar,uuid,bigint,character,dayu_platform.quant_policy_snapshots)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._capture_o16_portfolio_opening_physical_v1(uuid,uuid,bigint,character,uuid,varchar,uuid,bigint,character,dayu_platform.quant_policy_snapshots)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_platform._capture_o16_opening_physical_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_batch uuid,p_batch_version bigint,p_batch_sha character,
    p_unit uuid,p_unit_version bigint,p_unit_sha character,p_candidate uuid,p_security uuid,
    p_portfolio uuid,p_portfolio_version bigint,p_portfolio_sha character
) RETURNS TABLE (captured_at timestamptz,economic_head json,cash_accounts json,position_lots json,
    transactions json,postings json,projection_receipts json,genesis_authority json,opening_authority json,
    settlement_cash_account_id uuid,funding_artifact json,opening_artifact json,
    funding_bytes bytea,opening_bytes bytea,native_rowsets_root_sha256 character,
    genesis_manifest json,opening_manifest json,capture_document json,capture_bytes bytea)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' SET DateStyle='ISO, YMD' AS $body$
DECLARE
    ctx record;
BEGIN
    SELECT * INTO STRICT ctx FROM dayu_platform._read_o16_first_opening_context_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha,
        p_unit,p_unit_version,p_unit_sha,p_candidate,p_security,p_portfolio,p_portfolio_version,p_portfolio_sha);
    RETURN QUERY SELECT * FROM dayu_platform._capture_o16_portfolio_opening_physical_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,(ctx.slot).arm_id,(ctx.slot).arm_code,
        p_portfolio,p_portfolio_version,p_portfolio_sha,ctx.policy);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_OPENING_PHYSICAL_CAPTURE_INVALID';
END;
$body$;

ALTER FUNCTION dayu_platform._o16_opening_row_layout_v1(integer)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._o16_opening_row_layout_v1(integer)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

ALTER FUNCTION dayu_platform._encode_o16_opening_physical_row_v1(integer,json)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._encode_o16_opening_physical_row_v1(integer,json)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

ALTER FUNCTION dayu_platform._o16_opening_rowset_v1(integer,json[])
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._o16_opening_rowset_v1(integer,json[])
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

ALTER FUNCTION dayu_platform._o16_g02_economic_manifest_v1(dayu_platform.shadow_projection_receipts,json,bytea)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._o16_g02_economic_manifest_v1(dayu_platform.shadow_projection_receipts,json,bytea)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

ALTER FUNCTION dayu_platform._o16_opening_empty_rowsets_v1(uuid,uuid,bigint) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._o16_opening_empty_rowsets_v1(uuid,uuid,bigint)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

ALTER FUNCTION dayu_platform._capture_o16_opening_physical_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,uuid,uuid,uuid,bigint,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._capture_o16_opening_physical_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,uuid,uuid,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
